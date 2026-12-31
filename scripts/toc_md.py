# -*- coding: utf-8 -*-
"""生成 Markdown 目录（TOC）并校验锚点。

扫描行首 ``#`` / ``##`` / ``###``（默认到 3 级，可用 --depth 调整），
输出带 GitHub 风格锚点的 Markdown 列表；围栏代码块内的 ``#`` 不算标题。

用法：
  python scripts/toc_md.py "a.md"                  # 打印目录
  python scripts/toc_md.py "a.md" -o toc.md        # 写入文件
  python scripts/toc_md.py "a.md" --depth 2 --ordered
  python scripts/toc_md.py "a.md" --insert         # 写回文件（<!-- toc --> 区块）
  python scripts/toc_md.py "a.md" --check --strict # 校验 [text](#anchor)
  python scripts/toc_md.py "a.md" --json           # {toc, anchors, missing}
"""
import argparse
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*$")
OPEN_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
CLOSE_FENCE_RE = re.compile(r"^\s*([`~]{3,})\s*$")
LINK_RE = re.compile(r"!?\[([^\]]*)\]\(#([^)\s]+)\)")

TOC_START = "<!-- toc -->"
TOC_END = "<!-- /toc -->"


def iter_headings(lines):
    """返回 [(level, title, line_index)]；忽略围栏代码块与 TOC 标记区块。"""
    out = []
    fence_char = None
    fence_len = 0
    in_toc = False
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped == TOC_START:
            in_toc = True
            continue
        if stripped == TOC_END:
            in_toc = False
            continue
        if in_toc:
            continue
        if fence_char is not None:
            m = CLOSE_FENCE_RE.match(line)
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len:
                fence_char = None
            continue
        m = OPEN_FENCE_RE.match(line)
        if m:
            fence_char = m.group(1)[0]
            fence_len = len(m.group(1))
            continue
        m = HEADING_RE.match(line)
        if not m:
            continue
        title = re.sub(r"[ \t]+#+[ \t]*$", "", m.group(2)).strip()
        if title:
            out.append((len(m.group(1)), title, idx))
    return out


def strip_inline_markup(text):
    """剥掉行内代码 / 链接 / 强调标记，只留文本用于计算锚点。"""
    codes = []

    def keep_code(m):
        codes.append(m.group(1))
        return "\x00%d\x00" % (len(codes) - 1)

    s = re.sub(r"`+([^`]*)`+", keep_code, text)
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = s.replace("**", "").replace("__", "").replace("~~", "")
    s = s.replace("*", "")
    s = re.sub(r"(?<!\w)_([^_]+)_(?!\w)", r"\1", s)
    for i, code in enumerate(codes):
        s = s.replace("\x00%d\x00" % i, code)
    return s


def base_slug(text):
    """GitHub 风格锚点：小写、去标点、空格转连字符，保留中文/字母/数字/-/_。"""
    chars = []
    for ch in text.strip().lower():
        if ch.isspace():
            chars.append("-")
        elif ch.isalnum() or ch in "-_":
            chars.append(ch)
    return "".join(chars)


class Slugger:
    """重复标题追加 -1 / -2 …，与 GitHub 渲染的锚点去重一致。"""

    def __init__(self):
        self._seen = {}

    def slug(self, text):
        base = base_slug(strip_inline_markup(text))
        slug = base
        while slug in self._seen:
            self._seen[base] = self._seen.get(base, 0) + 1
            slug = "%s-%d" % (base, self._seen[base])
        self._seen[slug] = 0
        return slug


def build_toc(lines, depth=3, ordered=False):
    """从行列表生成目录行列表（不含标题行）。"""
    headings = [(lvl, title) for lvl, title, _ in iter_headings(lines) if lvl <= depth]
    if not headings:
        return []
    min_level = min(lvl for lvl, _ in headings)
    slugger = Slugger()
    entries = []
    for lvl, title in headings:
        slug = slugger.slug(title)
        indent = "  " * (lvl - min_level)
        marker = "1. " if ordered else "- "
        entries.append("%s%s[%s](#%s)" % (indent, marker, title, slug))
    return entries


def collect_anchors(lines):
    """所有标题的锚点（不按 --depth 截断，供校验使用）。"""
    slugger = Slugger()
    return [slugger.slug(title) for _, title, _ in iter_headings(lines)]


def collect_link_anchors(lines):
    """提取文件里 [text](#anchor) 引用的锚点（忽略围栏代码块）。"""
    out = []
    fence_char = None
    fence_len = 0
    for idx, line in enumerate(lines):
        if fence_char is not None:
            m = CLOSE_FENCE_RE.match(line)
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len:
                fence_char = None
            continue
        m = OPEN_FENCE_RE.match(line)
        if m:
            fence_char = m.group(1)[0]
            fence_len = len(m.group(1))
            continue
        for lm in LINK_RE.finditer(line):
            out.append((lm.group(2), lm.group(1), idx))
    return out


def find_missing(lines):
    """返回 [(anchor, text, line_index)]：引用了但标题里不存在的锚点（去重保序）。"""
    anchors = set(collect_anchors(lines))
    seen = set()
    missing = []
    for anchor, text, idx in collect_link_anchors(lines):
        if anchor in anchors or anchor in seen:
            continue
        seen.add(anchor)
        missing.append((anchor, text, idx))
    return missing


def render_toc(entries, prefix):
    lines = []
    if prefix:
        lines.extend([prefix + "目录", ""])
    lines.extend(entries)
    return "\n".join(lines) + "\n"


def apply_insert(text, block_lines):
    """把 TOC 区块写回原文：已有标记则替换，否则插到首个标题后。"""
    trail_nl = text.endswith("\n")
    lines = text.splitlines()
    start = None
    end = None
    for i, line in enumerate(lines):
        if line.strip() == TOC_START:
            start = i
            break
    if start is not None:
        for j in range(start + 1, len(lines)):
            if lines[j].strip() == TOC_END:
                end = j
                break
        if end is None:
            new_lines = lines[:start] + block_lines + lines[start + 1:]
        else:
            new_lines = lines[:start] + block_lines + lines[end + 1:]
    else:
        headings = iter_headings(lines)
        if not headings:
            return None
        after = headings[0][2] + 1
        rest = lines[after:]
        while rest and rest[0].strip() == "":
            rest = rest[1:]
        new_lines = lines[:after] + [""] + block_lines
        if rest:
            new_lines += [""] + rest
    out = "\n".join(new_lines)
    if trail_nl or not out.endswith("\n"):
        out += "\n"
    return out


def read_md(path):
    p = Path(path)
    if not p.exists():
        print("错误：找不到输入文件：%s" % path, file=sys.stderr)
        return None
    if not p.is_file():
        print("错误：输入路径不是文件：%s" % path, file=sys.stderr)
        return None
    try:
        text = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        print("错误：读取或解析文件失败：%s（%s）" % (path, exc), file=sys.stderr)
        return None
    if not text.strip():
        print("错误：输入文件为空：%s" % path, file=sys.stderr)
        return None
    return text


def write_text(path, content):
    p = Path(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    except OSError as exc:
        print("错误：写入文件失败：%s（%s）" % (path, exc), file=sys.stderr)
        return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="toc_md",
        description="扫描 Markdown 标题行，生成带 GitHub 风格锚点的目录，并支持写回与锚点校验。",
    )
    parser.add_argument("input", help="输入 Markdown 文件")
    parser.add_argument("-o", "--output", help="输出文件（不指定则打印到标准输出）")
    parser.add_argument("--depth", type=int, default=3, help="最大标题层级，1-6（默认 3）")
    parser.add_argument("--prefix", default="# ",
                        help='目录标题行前缀（默认 "# "，生成 "# 目录"；传空字符串则不生成标题行）')
    parser.add_argument("--ordered", action="store_true", help="用 1. 有序列表（默认 - 列表）")
    parser.add_argument("--links", action="store_true",
                        help="生成带 GitHub 风格 slug 锚点的链接目录（默认行为，兼容保留）")
    parser.add_argument("--insert", "--write", dest="insert", action="store_true",
                        help="把目录写回输入文件（<!-- toc --> … <!-- /toc --> 区块；无则插到首个标题后）")
    parser.add_argument("--check", action="store_true",
                        help="校验文件里的 [text](#anchor) 是否都指向本文件存在的标题")
    parser.add_argument("--strict", action="store_true", help="配合 --check：存在缺失锚点时退出码 1")
    parser.add_argument("--json", action="store_true", help="输出 {toc, anchors, missing} JSON")
    args = parser.parse_args(argv)

    if not 1 <= args.depth <= 6:
        print("错误：--depth 必须在 1 到 6 之间", file=sys.stderr)
        return 1
    text = read_md(args.input)
    if text is None:
        return 1
    lines = text.splitlines()
    entries = build_toc(lines, depth=args.depth, ordered=args.ordered)
    anchors = collect_anchors(lines)
    missing = find_missing(lines)

    if not entries and not args.check:
        print("错误：未找到可生成目录的标题（深度上限 %d）" % args.depth, file=sys.stderr)
        return 1

    if args.check:
        if args.json:
            print(json.dumps(
                {"toc": entries, "anchors": anchors, "missing": [m[0] for m in missing]},
                ensure_ascii=False, indent=2))
        elif missing:
            print("缺失锚点 %d 个：" % len(missing))
            for anchor, link_text, idx in missing:
                print("  - #%s（第 %d 行：[%s]）" % (anchor, idx + 1, link_text))
        else:
            print("锚点校验通过：所有链接锚点均存在")
        return 1 if (args.strict and missing) else 0

    content = render_toc(entries, args.prefix)
    if args.insert:
        block_lines = [TOC_START] + (content.rstrip("\n").splitlines() if content else []) + [TOC_END]
        updated = apply_insert(text, block_lines)
        if updated is None:
            print("错误：未找到可插入目录的标题（深度上限 %d）" % args.depth, file=sys.stderr)
            return 1
        if not write_text(args.input, updated):
            return 1
        if args.json:
            print(json.dumps(
                {"toc": entries, "anchors": anchors, "missing": [m[0] for m in missing],
                 "inserted": True, "input": args.input},
                ensure_ascii=False, indent=2))
        return 0

    if args.json:
        print(json.dumps(
            {"toc": entries, "anchors": anchors, "missing": [m[0] for m in missing]},
            ensure_ascii=False, indent=2))
        return 0

    if args.output:
        if not write_text(args.output, content):
            return 1
    else:
        sys.stdout.write(content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
