# -*- coding: utf-8 -*-
"""启发式抽取 Markdown 文档元数据：标题 / 作者 / 日期 / 关键词 / 语言（纯标准库）。

启发式口径：
  - 标题：首个 ATX H1（``# ...``，跳过代码围栏与已有 frontmatter），否则用文件名主干
  - 作者：已有 frontmatter 的 author，或正文中的「作者：/Author:/By ...」等常见模式
  - 日期：已有 frontmatter 的 date，或正文日期标签 / 正文日期 / 文件名日期，统一为 YYYY-MM-DD
  - 关键词：标题分词 + 正文高频词（英文单词 + 中文二元组，滤除停用词）Top-K
  - 语言：中文字符占（中文 + 拉丁字母）的比例，>= 0.5 判为 zh，否则 en，无字母为 unknown

用法：
  python scripts/meta_extract.py "a.md"                  # 预览键值摘要
  python scripts/meta_extract.py "a.md" --frontmatter    # 输出 YAML frontmatter
  python scripts/meta_extract.py "a.md" --json           # 输出 JSON
  python scripts/meta_extract.py "a.md" --apply          # 把 frontmatter 写回文件头
"""
import argparse
import json
import os
import re
import sys
from collections import Counter

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_H1_RE = re.compile(r"^#\s+(.+?)\s*#*\s*$")
_FM_DELIM_RE = re.compile(r"^---\s*$")

_EN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")

_EN_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "these", "those",
    "are", "was", "were", "been", "being", "have", "has", "had", "not", "but",
    "you", "your", "our", "its", "their", "his", "her", "they", "them", "we",
    "will", "would", "can", "could", "should", "may", "might", "into", "onto",
    "about", "above", "after", "before", "between", "under", "over", "than",
    "then", "there", "here", "when", "where", "which", "who", "what", "how",
    "all", "any", "each", "more", "most", "some", "such", "only", "also",
    "very", "just", "one", "two", "out", "off", "per", "via", "use", "used",
    "using", "is", "it", "to", "of", "in", "on", "at", "by", "as", "an", "a",
    "or", "if", "so", "do", "does", "did", "be", "no", "yes",
}
_CN_STOP_CHARS = set("的了和是在与及对为等中我们将这那也就都而其之以于并被把从到上下个一不有可要会能让给使")

_DATE_LABEL_RE = re.compile(
    r"(?:日期|发布时间|更新日期|更新时间|发布日期|date|published|updated)\s*[:：]\s*"
    r"(?:(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?|(\d{4})(\d{2})(\d{2}))",
    re.IGNORECASE,
)
_DATE_RE = re.compile(r"(?<!\d)(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?(?!\d)")
_DATE_FILE_RE = re.compile(r"(?<!\d)(\d{4})[-_.年]?(\d{2})[-_.月]?(\d{2})(?!\d)")
_AUTHOR_PATTERNS = [
    re.compile(r"^\s*(?:作者|author|作\s*者)\s*[:：|]\s*(.+?)\s*$", re.IGNORECASE),
    re.compile(r"^\s*(?:by|文\s*/)\s*(.+?)\s*$", re.IGNORECASE),
]


# ---------------------------------------------------------------- frontmatter

def split_frontmatter(text):
    """返回 (body, fm_dict)。已有 YAML frontmatter 仅解析简单的 key: value。"""
    lines = text.splitlines()
    if not lines or not _FM_DELIM_RE.match(lines[0]):
        return text, {}
    end = None
    for idx in range(1, len(lines)):
        if _FM_DELIM_RE.match(lines[idx]):
            end = idx
            break
    if end is None:
        return text, {}
    fm = {}
    for line in lines[1:end]:
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip().lower()] = v.strip().strip("\"'")
    body = "\n".join(lines[end + 1:])
    return body, fm


def strip_frontmatter(text):
    return split_frontmatter(text)[0]


# ---------------------------------------------------------------- 抽取

def extract_title(body, filename):
    lines = body.splitlines()
    fence = None
    for line in lines:
        m = _FENCE_RE.match(line)
        if m:
            marker = m.group(1)[0]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            continue
        if fence is not None:
            continue
        m = _H1_RE.match(line.strip())
        if m:
            title = m.group(1).strip()
            if title:
                return title
    stem = os.path.splitext(os.path.basename(filename))[0]
    return stem


def _clean_person(value):
    v = value.strip()
    v = re.sub(r"[*_`]+", "", v).strip()
    v = re.sub(r"[（(].*$", "", v).strip()
    if not v or len(v) > 60:
        return ""
    return v


def extract_author(body, filename, fm):
    existing = fm.get("author", "")
    if existing:
        return _clean_person(existing)
    for line in body.splitlines():
        for pat in _AUTHOR_PATTERNS:
            m = pat.match(line)
            if m:
                cand = _clean_person(m.group(1))
                if cand:
                    return cand
    return ""


def _fmt_date(y, mo, d):
    try:
        yi, mi, di = int(y), int(mo), int(d)
    except ValueError:
        return ""
    if not (1900 <= yi <= 2100 and 1 <= mi <= 12 and 1 <= di <= 31):
        return ""
    return "%04d-%02d-%02d" % (yi, mi, di)


def extract_date(body, filename, fm):
    existing = fm.get("date", "")
    if existing:
        m = _DATE_RE.search(existing) or _DATE_FILE_RE.search(existing)
        if m:
            norm = _fmt_date(m.group(1), m.group(2), m.group(3))
            if norm:
                return norm
        if re.match(r"^\d{4}-\d{2}-\d{2}$", existing):
            return existing
    # 1) 带标签的日期
    for m in _DATE_LABEL_RE.finditer(body):
        if m.group(1):
            norm = _fmt_date(m.group(1), m.group(2), m.group(3))
        else:
            norm = _fmt_date(m.group(4), m.group(5), m.group(6))
        if norm:
            return norm
    # 2) 正文中任意日期
    for m in _DATE_RE.finditer(body):
        norm = _fmt_date(m.group(1), m.group(2), m.group(3))
        if norm:
            return norm
    # 3) 文件名日期
    stem = os.path.splitext(os.path.basename(filename))[0]
    for m in _DATE_FILE_RE.finditer(stem):
        norm = _fmt_date(m.group(1), m.group(2), m.group(3))
        if norm:
            return norm
    return ""


def _tokens(text, include_cjk_runs=False):
    out = []
    for m in _EN_TOKEN_RE.finditer(text):
        w = m.group(0).lower()
        if len(w) >= 2 and w not in _EN_STOP:
            out.append(w)
    for m in _CJK_RUN_RE.finditer(text):
        run = m.group(0)
        if include_cjk_runs and len(run) >= 2:
            out.append(run)
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg[0] in _CN_STOP_CHARS or bg[1] in _CN_STOP_CHARS:
                continue
            out.append(bg)
    return out


def extract_keywords(title, body, top_k=8):
    counts = Counter()
    order = {}

    def bump(tok, weight):
        if tok not in order:
            order[tok] = len(order)
        counts[tok] += weight

    # 标题词权重更高：标题完整中文串 + 标题切分
    for tok in _tokens(title, include_cjk_runs=True):
        bump(tok, 3)
    for tok in _tokens(body):
        bump(tok, 1)
    ranked = sorted(counts, key=lambda t: (-counts[t], order[t]))
    kws = []
    for tok in ranked:
        if tok in kws:
            continue
        kws.append(tok)
        if len(kws) >= top_k:
            break
    return kws


def extract_language(text):
    cjk = len(_CJK_RE.findall(text))
    latin = len(_LATIN_RE.findall(text))
    total = cjk + latin
    if total == 0:
        return "unknown", 0.0
    ratio = round(cjk / total, 3)
    language = "zh" if ratio >= 0.5 else "en"
    return language, ratio


def extract_metadata(text, filename, top_k=8):
    body, fm = split_frontmatter(text)
    title = extract_title(body, filename)
    author = extract_author(body, filename, fm)
    date = extract_date(body, filename, fm)
    keywords = extract_keywords(title, body, top_k=top_k) if body.strip() else []
    language, ratio = extract_language(body)
    return {
        "title": title,
        "author": author,
        "date": date,
        "keywords": keywords,
        "language": language,
        "chinese_ratio": ratio,
    }


# ---------------------------------------------------------------- 输出

def _yaml_str(value):
    s = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return '"%s"' % s


def to_frontmatter(meta):
    lines = ["---"]
    lines.append("title: " + _yaml_str(meta["title"]))
    if meta["author"]:
        lines.append("author: " + _yaml_str(meta["author"]))
    if meta["date"]:
        lines.append("date: " + _yaml_str(meta["date"]))
    kw = ", ".join(_yaml_str(k) for k in meta["keywords"])
    lines.append("keywords: [%s]" % kw)
    lines.append("language: %s" % meta["language"])
    lines.append("chinese_ratio: %s" % meta["chinese_ratio"])
    lines.append("---")
    return "\n".join(lines) + "\n"


def _plain_summary(meta):
    lines = ["title: %s" % meta["title"]]
    if meta["author"]:
        lines.append("author: %s" % meta["author"])
    if meta["date"]:
        lines.append("date: %s" % meta["date"])
    lines.append("keywords: %s" % ", ".join(meta["keywords"]))
    lines.append("language: %s" % meta["language"])
    lines.append("chinese_ratio: %s" % meta["chinese_ratio"])
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="启发式抽取 Markdown 元数据（frontmatter / JSON）")
    ap.add_argument("path", help="输入 .md 文件")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--frontmatter", action="store_true", help="输出 YAML frontmatter")
    ap.add_argument("--apply", action="store_true", help="把 YAML frontmatter 写回文件头")
    a = ap.parse_args()

    if not os.path.isfile(a.path):
        sys.stderr.write("[错误] 找不到文件：%s\n" % a.path)
        return 1
    try:
        raw = open(a.path, encoding="utf-8-sig").read()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[错误] 读取失败：%s\n" % e)
        return 1

    meta = extract_metadata(raw, a.path)
    front = to_frontmatter(meta)

    if a.apply:
        body = strip_frontmatter(raw)
        if body and not body.startswith("\n"):
            new_text = front + "\n" + body
        else:
            new_text = front + body
        try:
            with open(a.path, "w", encoding="utf-8", newline="") as f:
                f.write(new_text)
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[错误] 写入失败：%s\n" % e)
            return 1

    if a.json:
        print(json.dumps(meta, ensure_ascii=False, indent=2))
    elif a.frontmatter or a.apply:
        sys.stdout.write(front)
    else:
        print(_plain_summary(meta))
    return 0


if __name__ == "__main__":
    sys.exit(main())
