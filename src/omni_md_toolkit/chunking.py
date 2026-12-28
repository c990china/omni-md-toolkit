# -*- coding: utf-8 -*-
"""RAG-ready Markdown 分块内核（纯标准库实现，可被脚本/库直接调用）。

设计目标：把任意 Markdown 切成适合向量库/RAG 索引的连续片段，同时保证：

* **稳定可复现**：每个 chunk 的 ``id`` 由 ``text + char_start`` 的 sha256 前缀生成，
  同一输入重复运行得到完全一致的 id/顺序/边界。
* **字符覆盖完整**：``char_start..char_end`` 是对原文的半开区间，所有块并集覆盖
  ``[0, len(text))``，不丢字符；开启 overlap 时只多不少（相邻块有重叠但不留洞）。
* **结构安全边界**：绝不在 GFM 表格行内、围栏代码块内、一个列表项中间断开。
  当某个受保护结构本身超过上限时，允许该块超限以保持完整，并标记 ``oversize=True``。
* **无外部依赖**：token 数使用近似估算（见 ``approx_token_count``），不依赖 tiktoken 等分词库。

策略：

* ``heading``：优先按 h2/h3 标题分段，段内按 ``max_chars`` 打包，超长再按字符窗口
  （带 ``overlap_chars``）切分。
* ``chars``：按字符窗口 + ``overlap_chars`` 滑动切分（仍遵守结构安全边界）。
* ``token``：按近似 token 上限 ``max_tokens`` 切分，重叠取 ``overlap_tokens``；
  内部换算为等价字符预算 ``max_tokens * 4``，以保证近似 token 不超上限。

中文（CJK）感知断块：

* 切分点优先落在句末标点（。！？；…）、段落/换行、列表项边界，其次是中文逗号等
  标点或英文空白；英文仍按词/空格边界，不在英文单词中间断开。
* 默认（``tokenizer="heuristic"``）在纯标准库下工作：CJK 连续串只在标点/换行/
  中英交界处断，**不会从中文词中间硬切**；仅当一段 CJK 连续串超过上限且窗口内
  没有任何标点/空白可断时，才退化为字符硬切（见 ``_snap_end_cjk`` 注释）。
* 若环境已安装 jieba（``import jieba`` 成功），可用 ``tokenizer="jieba"`` 按词边界
  断句；未安装时选择 ``jieba`` 会给出明确的 ``ValueError``，不硬依赖 jieba。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

__all__ = [
    "Chunk",
    "chunk_markdown",
    "iter_headings",
    "approx_token_count",
    "check_coverage",
]

# ------------------------------------------------------------------ 正则与辅助

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
_LIST_ITEM_RE = re.compile(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+")

# CJK 相关字符集合（用于启发式断句；不依赖 jieba）
_SENTENCE_END = set("。！？；…")
_SECONDARY_PUNCT = set("，、：,;:、」』）》】”’")
_CLOSING_AFTER_SENTENCE = set("」』）》】”’\"')")
_CJK_RANGES = (
    (0x3400, 0x4DBF),   # CJK Extension A
    (0x4E00, 0x9FFF),   # CJK Unified Ideographs
    (0xF900, 0xFAFF),   # CJK Compatibility Ideographs
    (0x20000, 0x2A6DF), # CJK Extension B
    (0x30000, 0x3134F), # CJK Extension G/H
)


def _is_cjk_char(ch: str) -> bool:
    if not ch:
        return False
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _CJK_RANGES)


def _is_cjk_text(text: str) -> bool:
    return any(_is_cjk_char(ch) for ch in text)


def _jieba_boundaries(text: str) -> set[int]:
    """用 jieba 词边界构造可断位置集合（位置为边界下标）。

    仅在显式指定 ``tokenizer="jieba"`` 时调用；jieba 是可选依赖，缺失时抛出
    中文 ``ValueError``，不会静默退回导致行为不一致。
    """
    try:
        import jieba  # type: ignore
    except ImportError as exc:  # pragma: no cover - 依赖环境是否安装 jieba
        raise ValueError(
            "tokenizer='jieba' 需要安装 jieba（pip install jieba）；"
            "未安装时请使用默认的 heuristic 中文启发式断句"
        ) from exc
    boundaries: set[int] = set()
    pos = 0
    for token in jieba.cut(text, cut_all=False):
        pos += len(token)
        boundaries.add(pos)
    return boundaries


def _is_safe_boundary(pos: int, atoms: list[_Atom]) -> bool:
    """边界 pos 是否不落在受保护原子（表格/代码块/列表项）内部。"""
    atom = _atom_containing(pos, atoms)
    return atom is None or not atom.protected


def _snap_end_cjk(
    text: str,
    s: int,
    e: int,
    limit_chars: int,
    atoms: list[_Atom],
    jieba_bounds: set[int] | None,
) -> int:
    """把右边界 e 向前对齐到对中文/英文友好的断点（不越过 e，保证不超上限）。

    优先级：
    1. 句末标点（。！？；…，以及后接空白/行尾的英文 .!?）之后；
    2. 换行/段落/列表项边界（含换行之后，以及行首列表标记之前）；
    3. 中文次级标点（，、：等）、中英字符交界、英文空格、jieba 词边界；
    4. 若窗口内不存在任何上述断点（例如超长且无标点的 CJK 连续串），退化为
       字符硬切（返回 e）。这是唯一允许从 CJK 串中间切开的兜底分支。
    """
    if e >= len(text) or e <= s:
        return e
    window_min = s + max(1, min(limit_chars, e - s) // 5)
    best_sentence = -1
    best_break = -1
    for pos in range(s + 1, e + 1):
        if not _is_safe_boundary(pos, atoms):
            continue
        prev_ch = text[pos - 1]
        next_ch = text[pos] if pos < len(text) else ""
        rank0 = False
        if prev_ch in _SENTENCE_END:
            rank0 = True
            if next_ch in _CLOSING_AFTER_SENTENCE:
                continue
        elif prev_ch in ".!?" and (next_ch == "" or next_ch.isspace()):
            rank0 = True
        if rank0:
            if pos >= window_min:
                best_sentence = pos
            continue
        if prev_ch == "\n":
            if pos >= window_min:
                best_break = pos
            continue
        if prev_ch.isspace():
            if pos >= window_min:
                best_break = pos
            continue
        if prev_ch in _SECONDARY_PUNCT:
            if pos >= window_min:
                best_break = pos
            continue
        if next_ch and _is_cjk_char(prev_ch) != _is_cjk_char(next_ch):
            # 中英/中文与数字交界处，不会切断任一侧的连续串
            if pos >= window_min:
                best_break = pos
            continue
        if jieba_bounds is not None and pos in jieba_bounds:
            if pos >= window_min:
                best_break = pos
            continue
    if best_sentence > s:
        return best_sentence
    if best_break > s:
        return best_break
    # 兜底：窗口内无标点/空白/词边界可断（超长 CJK 连续串），按字符硬切。
    return e


def approx_token_count(text: str) -> int:
    """近似 token 数（无外部依赖）。

    这里采用 ``len(text) // 4`` 作为保守近似（英文约 4 字符/token，中文约 1 字≈1~2
    token，按 4 字符估算虽偏粗但对切片上限是安全的）。空串为 0；非空至少返回 1。
    该值仅用于分块预算与统计，不等同于任何具体模型的真实 tokenizer 计数。
    """
    if not text:
        return 0
    return max(1, len(text) // 4)


@dataclass
class Chunk:
    """一个 RAG 分块。``text`` 恒等于原文 ``[char_start:char_end]`` 的切片。"""

    id: str
    text: str
    heading_path: list[str]
    char_start: int
    char_end: int
    token_count: int
    oversize: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "heading_path": list(self.heading_path),
            "char_start": self.char_start,
            "char_end": self.char_end,
            "token_count": self.token_count,
            "oversize": self.oversize,
        }


@dataclass
class _Atom:
    """解析出的最小结构单元，offsets 为原文半开区间。"""

    start: int
    end: int
    kind: str  # heading / fence / table / list / para
    level: int = 0  # heading 级别
    heading_path: list[str] = field(default_factory=list)
    protected: bool = False  # 不允许在内部断开


def _chunk_id(text: str, char_start: int) -> str:
    raw = text + str(char_start)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _is_table_sep(line: str) -> bool:
    stripped = line.strip()
    if "|" not in stripped:
        return False
    cells = stripped.strip("|").split("|")
    if not cells:
        return False
    return all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in cells)


def _lines_with_offsets(text: str) -> list[tuple[int, int, str]]:
    """返回 ``(start, end, content_no_newline)``；start/end 含行尾换行。"""
    out: list[tuple[int, int, str]] = []
    pos = 0
    for raw in text.splitlines(keepends=True):
        end = pos + len(raw)
        content = raw.rstrip("\r\n")
        out.append((pos, end, content))
        pos = end
    if pos < len(text):
        raw = text[pos:]
        out.append((pos, len(text), raw.rstrip("\r\n")))
    return out


def _consume_fence(lines: list[tuple[int, int, str]], i: int) -> int:
    """从 fence 起始行 i 起消费到闭合行（含）；未闭合则消费到文末。返回下一行下标。"""
    _, _, first = lines[i]
    m = _FENCE_OPEN_RE.match(first)
    marker = m.group(1) if m else "```"
    ch = marker[0]
    length = len(marker)
    close_re = re.compile(rf"^\s{{0,3}}{re.escape(ch)}{{{length},}}\s*$")
    j = i + 1
    while j < len(lines):
        if close_re.match(lines[j][2]):
            return j + 1
        j += 1
    return j


def _parse_atoms(text: str, keep_tables: bool, keep_code: bool) -> list[_Atom]:
    """把原文解析成连续覆盖的原子单元（空白并入相邻原子，保证无丢字符）。"""
    lines = _lines_with_offsets(text)
    if not lines:
        return []

    raw_atoms: list[_Atom] = []
    stack: list[tuple[int, str]] = []
    n = len(lines)
    i = 0

    def path_now() -> list[str]:
        return [title for _, title in stack]

    while i < n:
        start, end, content = lines[i]
        if not content.strip():
            i += 1
            continue

        # 1) 围栏代码块（内部标题不作为标题解析）
        fm = _FENCE_OPEN_RE.match(content)
        if fm:
            j = _consume_fence(lines, i)
            atom_end = lines[j - 1][1]
            raw_atoms.append(_Atom(start, atom_end, "fence",
                                   heading_path=path_now(),
                                   protected=bool(keep_code)))
            i = j
            continue

        # 2) 标题
        hm = _HEADING_RE.match(content)
        if hm:
            level = len(hm.group(1))
            title = hm.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            raw_atoms.append(_Atom(start, end, "heading", level=level,
                                   heading_path=path_now(), protected=False))
            i += 1
            continue

        # 3) GFM 表格：header 行 + 分隔行 + 后续含 | 的非空行
        if "|" in content and i + 1 < n and _is_table_sep(lines[i + 1][2]):
            j = i + 2
            while j < n:
                nxt = lines[j][2]
                if not nxt.strip() or "|" not in nxt:
                    break
                if _FENCE_OPEN_RE.match(nxt) or _HEADING_RE.match(nxt):
                    break
                j += 1
            atom_end = lines[j - 1][1]
            raw_atoms.append(_Atom(start, atom_end, "table",
                                   heading_path=path_now(),
                                   protected=bool(keep_tables)))
            i = j
            continue

        # 4) 列表项：从列表标记行延续到空行/新列表项/其他结构（整项保护）
        if _LIST_ITEM_RE.match(content):
            j = i + 1
            while j < n:
                nxt = lines[j][2]
                if not nxt.strip():
                    break
                if _LIST_ITEM_RE.match(nxt) or _FENCE_OPEN_RE.match(nxt) or _HEADING_RE.match(nxt):
                    break
                if "|" in nxt and j + 1 < n and _is_table_sep(lines[j + 1][2]):
                    break
                j += 1
            atom_end = lines[j - 1][1]
            raw_atoms.append(_Atom(start, atom_end, "list",
                                   heading_path=path_now(), protected=True))
            i = j
            continue

        # 5) 普通段落：直到空行或下一个结构起始
        j = i + 1
        while j < n:
            nxt = lines[j][2]
            if not nxt.strip():
                break
            if _FENCE_OPEN_RE.match(nxt) or _HEADING_RE.match(nxt) or _LIST_ITEM_RE.match(nxt):
                break
            if "|" in nxt and j + 1 < n and _is_table_sep(lines[j + 1][2]):
                break
            j += 1
        atom_end = lines[j - 1][1]
        raw_atoms.append(_Atom(start, atom_end, "para",
                               heading_path=path_now(), protected=False))
        i = j

    if not raw_atoms:
        return []

    # 让原子连续覆盖全文：首原子吸收开头空白，中间/尾部空白并入前一个原子
    for idx, atom in enumerate(raw_atoms):
        atom.start = 0 if idx == 0 else raw_atoms[idx - 1].end
        if idx + 1 < len(raw_atoms):
            atom.end = raw_atoms[idx + 1].start
        else:
            atom.end = len(text)
    return raw_atoms


def _atom_containing(pos: int, atoms: list[_Atom]) -> _Atom | None:
    """返回严格包含 pos（start < pos < end）的原子；边界处返回 None。"""
    lo, hi = 0, len(atoms) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        atom = atoms[mid]
        if pos <= atom.start:
            hi = mid - 1
        elif pos >= atom.end:
            lo = mid + 1
        else:
            return atom
    return None


def _adjust_end(s: int, e: int, span_end: int, atoms: list[_Atom]) -> int:
    """把切分右边界调到安全位置：不落在受保护原子内部。"""
    if e >= span_end:
        return span_end
    atom = _atom_containing(e, atoms)
    if atom is None or not atom.protected:
        return e
    if atom.start > s:
        # 受保护块在窗口末尾开始：把边界退到块首，整块留给下一块
        return atom.start
    # 当前块就始于该受保护原子：必须整块带走（可能超限，由调用方标 oversize）
    return min(atom.end, span_end)


def _adjust_start(pos: int, prev_s: int, prev_e: int, span_start: int,
                  atoms: list[_Atom]) -> int:
    """把下一块左边界调到安全位置，且保证严格前进（避免死循环）。"""
    if pos < span_start:
        pos = span_start
    if pos <= prev_s:
        pos = prev_s + 1
    if pos >= prev_e:
        return prev_e
    atom = _atom_containing(pos, atoms)
    if atom is None or not atom.protected:
        return pos
    if atom.start > prev_s and atom.start >= span_start:
        return atom.start  # 退到保护块首，重叠稍多但安全
    return prev_e  # 无法安全回退：放弃本段重叠


def _split_span(span_start: int, span_end: int, atoms: list[_Atom],
                limit_chars: int, overlap_chars: int,
                text: str, jieba_bounds: set[int] | None) -> list[tuple[int, int]]:
    if span_start >= span_end:
        return []
    spans: list[tuple[int, int]] = []
    s = span_start
    while s < span_end:
        target = s + limit_chars
        if target >= span_end:
            e = span_end
        else:
            e = _adjust_end(s, target, span_end, atoms)
            if e > s and e < span_end:
                e = _snap_end_cjk(text, s, e, limit_chars, atoms, jieba_bounds)
        if e <= s:
            e = min(span_end, s + 1)
        spans.append((s, e))
        if e >= span_end:
            break
        chunk_len = e - s
        if overlap_chars > 0 and chunk_len > overlap_chars:
            ns = e - overlap_chars
        else:
            ns = e
        s = _adjust_start(ns, s, e, span_start, atoms)
    return spans


def _heading_path_at(offset_end: int, atoms: list[_Atom]) -> list[str]:
    """取块结束位置之前（不含结束点）最后一个标题所确定的 heading_path。"""
    path: list[str] = []
    for atom in atoms:
        if atom.start >= offset_end:
            break
        if atom.kind == "heading":
            path = list(atom.heading_path)
    return path


def _build_chunk(text: str, start: int, end: int, path: list[str],
                 oversize: bool) -> Chunk:
    chunk_text = text[start:end]
    return Chunk(
        id=_chunk_id(chunk_text, start),
        text=chunk_text,
        heading_path=path,
        char_start=start,
        char_end=end,
        token_count=approx_token_count(chunk_text),
        oversize=oversize,
    )


def iter_headings(text: str) -> list[tuple[int, str, int, list[str]]]:
    """返回标题清单 ``[(level, title, char_start, heading_path), ...]``（忽略围栏代码块内 ``#``）。"""
    atoms = _parse_atoms(text, keep_tables=True, keep_code=True)
    out: list[tuple[int, str, int, list[str]]] = []
    for atom in atoms:
        if atom.kind == "heading" and atom.heading_path:
            out.append((atom.level, atom.heading_path[-1], atom.start, list(atom.heading_path)))
    return out


def check_coverage(chunks: list[Chunk], text_length: int) -> dict:
    """校验 char_start/char_end 是否覆盖 ``[0, text_length)`` 且无空洞。

    允许 overlap（相邻区间重叠），不允许任何字符没有被覆盖。返回结构化报告。
    """
    if not chunks:
        ok = text_length == 0
        return {
            "ok": ok,
            "starts_at_zero": ok,
            "ends_at_text_length": ok,
            "no_gaps": ok,
            "gaps": [] if ok else [[0, text_length]],
            "covered_chars": 0,
            "overlap_chars": 0,
        }
    intervals = sorted((c.char_start, c.char_end) for c in chunks)
    gaps: list[list[int]] = []
    overlap_total = 0
    cursor = 0
    if intervals[0][0] > 0:
        gaps.append([0, intervals[0][0]])
    for start, end in intervals:
        if end <= start:
            continue
        if start > cursor:
            gaps.append([cursor, start])
            cursor = end
        else:
            if start < cursor:
                overlap_total += max(0, min(end, cursor) - start)
            if end > cursor:
                cursor = end
    if cursor < text_length:
        gaps.append([cursor, text_length])
    covered = text_length - sum(end - start for start, end in gaps)
    return {
        "ok": not gaps,
        "starts_at_zero": intervals[0][0] == 0,
        "ends_at_text_length": max(end for _, end in intervals) == text_length,
        "no_gaps": not gaps,
        "gaps": gaps,
        "covered_chars": covered,
        "overlap_chars": overlap_total,
    }


# ------------------------------------------------------------------ 主入口

def chunk_markdown(
    text: str,
    strategy: str = "heading",
    max_chars: int = 2000,
    max_tokens: int = 600,
    overlap_chars: int = 200,
    overlap_tokens: int = 0,
    keep_tables: bool = True,
    keep_code: bool = True,
    tokenizer: str = "heuristic",
    boundary_levels: tuple[int, ...] = (2, 3),
) -> list[Chunk]:
    """把 Markdown 文本切成 RAG-ready 分块列表。

    参数
    ----
    text: 原始 Markdown 文本。
    strategy: ``heading`` / ``chars`` / ``token``。
    max_chars: 字符上限（heading/chars 使用）。
    max_tokens: 近似 token 上限（token 策略使用）。
    overlap_chars: 相邻块字符重叠量（heading/chars 使用；heading 仅超长段内切时生效）。
    overlap_tokens: 相邻块近似 token 重叠量（token 策略使用）。
    keep_tables: True 时 GFM 表格整体保护，不在行间断开。
    keep_code: True 时围栏代码块整体保护，不在块内断开。
    tokenizer: ``heuristic``（默认，纯标准库 CJK 启发式）或 ``jieba``（按词边界，
        需要环境已安装 jieba）。
    boundary_levels: heading 策略在哪些标题级别切段（默认 ``(2, 3)``）。

    返回 ``list[Chunk]``；每个 Chunk 的 ``text`` 严格等于 ``text[char_start:char_end]``。
    """
    if strategy not in ("heading", "chars", "token"):
        raise ValueError(f"不支持的分块策略: {strategy!r}（可选 heading / chars / token）")
    if tokenizer not in ("heuristic", "jieba"):
        raise ValueError(f"不支持的分词器: {tokenizer!r}（可选 heuristic / jieba）")
    if max_chars <= 0:
        raise ValueError("max_chars 必须为正整数")
    if max_tokens <= 0:
        raise ValueError("max_tokens 必须为正整数")
    if overlap_chars < 0:
        raise ValueError("overlap_chars 不能为负数")
    if overlap_tokens < 0:
        raise ValueError("overlap_tokens 不能为负数")
    boundary_levels = tuple(boundary_levels)
    if not boundary_levels or any(not isinstance(lv, int) or not 1 <= lv <= 6
                                  for lv in boundary_levels):
        raise ValueError("boundary_levels 必须为 1-6 的整数序列且不能为空")
    if not text or not text.strip():
        return []
    jieba_bounds = _jieba_boundaries(text) if tokenizer == "jieba" else None

    atoms = _parse_atoms(text, keep_tables=keep_tables, keep_code=keep_code)
    if not atoms:
        return []

    if strategy == "token":
        limit_chars = max_tokens * 4
        overlap = overlap_tokens * 4
        chars_limit_for_oversize = None
    elif strategy == "chars":
        limit_chars = max_chars
        overlap = overlap_chars
        chars_limit_for_oversize = max_chars
    else:  # heading
        limit_chars = max_chars
        overlap = overlap_chars
        chars_limit_for_oversize = max_chars

    groups: list[tuple[int, int]] = []
    if strategy == "heading":
        boundaries = [
            idx for idx, atom in enumerate(atoms)
            if atom.kind == "heading" and atom.level in boundary_levels
        ]
        if not boundaries:
            groups.append((0, len(text)))
        else:
            # 首个 h2/h3 之前的 h1/前言并入第一组；其后每个 h2/h3 起新组
            starts = [0]
            for idx in boundaries[1:]:
                st = atoms[idx].start
                if st > starts[-1]:
                    starts.append(st)
            for idx, st in enumerate(starts):
                en = starts[idx + 1] if idx + 1 < len(starts) else len(text)
                groups.append((st, en))
    else:
        groups.append((0, len(text)))

    chunks: list[Chunk] = []
    for span_start, span_end in groups:
        for start, end in _split_span(span_start, span_end, atoms, limit_chars, overlap,
                                      text, jieba_bounds):
            chunk_text = text[start:end]
            if strategy == "token":
                oversize = approx_token_count(chunk_text) > max_tokens
            else:
                oversize = len(chunk_text) > (chars_limit_for_oversize or max_chars)
            path = _heading_path_at(end, atoms)
            chunks.append(_build_chunk(text, start, end, path, oversize))
    return chunks
