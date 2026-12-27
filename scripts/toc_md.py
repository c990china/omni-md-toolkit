# -*- coding: utf-8 -*-
"""生成 Markdown 目录（TOC）。

扫描行首 ``#`` / ``##`` / ``###``（默认到 3 级，可用 --depth 调整），
输出带 GitHub 风格锚点的 Markdown 列表；围栏代码块内的 ``#`` 不算标题。

用法：
  python scripts/toc_md.py "a.md"                  # 打印目录
  python scripts/toc_md.py "a.md" -o toc.md        # 写入文件
  python scripts/toc_md.py "a.md" --depth 2 --ordered
"""
import argparse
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


def iter_headings(lines):
    """返回 [(level, title, line_index)]；忽略围栏代码块内部的 ``#``。"""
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
        m = HEADING_RE.match(line)
        if not m:
            continue
        title = re.sub(r"[ \t]+#+[ \t]*$", "", m.group(2)).strip()
        if title:
            out.append((len(m.group(1)), title, idx))
    return out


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
        base = base_slug(text)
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


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="toc_md",
        description="扫描 Markdown 标题行，生成带 GitHub 风格锚点的目录。",
    )
    parser.add_argument("input", help="输入 Markdown 文件")
    parser.add_argument("-o", "--output", help="输出文件（不指定则打印到标准输出）")
    parser.add_argument("--depth", type=int, default=3, help="最大标题层级，1-6（默认 3）")
    parser.add_argument("--prefix", default="# ",
                        help='目录标题行前缀（默认 "# "，生成 "# 目录"；传空字符串则不生成标题行）')
    parser.add_argument("--ordered", action="store_true", help="用 1. 有序列表（默认 - 列表）")
    args = parser.parse_args(argv)

    if not 1 <= args.depth <= 6:
        print("错误：--depth 必须在 1 到 6 之间", file=sys.stderr)
        return 1
    text = read_md(args.input)
    if text is None:
        return 1
    entries = build_toc(text.splitlines(), depth=args.depth, ordered=args.ordered)
    if not entries:
        print("错误：未找到可生成目录的标题（深度上限 %d）" % args.depth, file=sys.stderr)
        return 1

    lines = []
    if args.prefix:
        lines.extend([args.prefix + "目录", ""])
    lines.extend(entries)
    content = "\n".join(lines) + "\n"

    if args.output:
        out_path = Path(args.output)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(content, encoding="utf-8")
        except OSError as exc:
            print("错误：写入文件失败：%s（%s）" % (args.output, exc), file=sys.stderr)
            return 1
    else:
        sys.stdout.write(content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
