# -*- coding: utf-8 -*-
"""按给定顺序合并多个 Markdown 文件。

块与块之间以空行分隔；可选在正文前生成目录（--toc）和标题说明行（--title）。

用法：
  python scripts/merge_md.py a.md b.md -o merged.md
  python scripts/merge_md.py a.md b.md --toc --title "合集" -o merged.md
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
    chars = []
    for ch in text.strip().lower():
        if ch.isspace():
            chars.append("-")
        elif ch.isalnum() or ch in "-_":
            chars.append(ch)
    return "".join(chars)


class Slugger:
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
        prog="merge_md",
        description="按给定顺序合并多个 Markdown 文件（空行分隔，可选目录与标题）。",
    )
    parser.add_argument("inputs", nargs="+", help="待合并的 Markdown 文件（按给定顺序）")
    parser.add_argument("-o", "--output", help="输出文件（不指定则打印到标准输出）")
    parser.add_argument("--toc", action="store_true", help="在正文前生成目录")
    parser.add_argument("--title", help='生成 "# 标题" 及说明行')
    args = parser.parse_args(argv)

    if args.title is not None and not args.title.strip():
        print("错误：--title 不能为空", file=sys.stderr)
        return 1

    blocks = []
    for path in args.inputs:
        text = read_md(path)
        if text is None:
            return 1
        blocks.append(text.strip())
    body = "\n\n".join(blocks)

    parts = []
    if args.title is not None:
        header = [
            "# " + args.title.strip(),
            "",
            "> 本文档由 omni-md-toolkit merge 合并自 %d 个 Markdown 文件。" % len(blocks),
        ]
        parts.append("\n".join(header))
    if args.toc:
        entries = build_toc(body.splitlines(), depth=3, ordered=False)
        if entries:
            parts.append("\n".join(entries))
    parts.append(body)
    content = "\n\n".join(parts) + "\n"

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
