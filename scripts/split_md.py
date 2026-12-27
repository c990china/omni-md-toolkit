# -*- coding: utf-8 -*-
"""按标题级别把一个 Markdown 拆成多个文件。

默认按 h2 拆分：每个目标标题开启一个文件，文件名用标题的 GitHub 风格 slug；
首个目标标题之前的前置内容写入 ``_front.md``。围栏代码块内的 ``#`` 不会触发拆分。

用法：
  python scripts/split_md.py "a.md" --dir out
  python scripts/split_md.py "a.md" --dir out --by h3 --index --overwrite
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
    chars = []
    for ch in text.strip().lower():
        if ch.isspace():
            chars.append("-")
        elif ch.isalnum() or ch in "-_":
            chars.append(ch)
    return "".join(chars)


def parse_level(value):
    raw = str(value).strip().lower()
    if raw.startswith("#") and not raw.strip("#"):
        return len(raw) if 1 <= len(raw) <= 6 else None
    s = raw
    if s.startswith("h"):
        s = s[1:]
    elif s.startswith("#"):
        s = s.lstrip("#")
    if s not in {"1", "2", "3", "4", "5", "6"}:
        return None
    return int(s)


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


def _unique_filename(title, used):
    base = base_slug(title) or "section"
    name = base
    counter = 0
    while name in used:
        counter += 1
        name = "%s-%d" % (base, counter)
    used.add(name)
    return name + ".md"


def _block_content(lines):
    block = list(lines)
    while block and not block[-1].strip():
        block.pop()
    return "\n".join(block).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="split_md",
        description="按指定标题级别拆分 Markdown 文件，文件名为标题 slug。",
    )
    parser.add_argument("input", help="输入 Markdown 文件")
    parser.add_argument("--dir", required=True, help="输出目录（自动创建）")
    parser.add_argument("--by", default="h2", help="按哪一级标题拆分：h1-h6 或 1-6（默认 h2）")
    parser.add_argument("--index", action="store_true", help="额外生成 index.md 目录")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的输出文件")
    args = parser.parse_args(argv)

    level = parse_level(args.by)
    if level is None:
        print("错误：--by 只能是 h1-h6 或 1-6，收到：%s" % args.by, file=sys.stderr)
        return 1
    text = read_md(args.input)
    if text is None:
        return 1
    lines = text.splitlines()
    target_headings = [(lvl, title, idx) for lvl, title, idx in iter_headings(lines) if lvl == level]
    if not target_headings:
        print("错误：未找到 h%d 标题，无法拆分：%s" % (level, args.input), file=sys.stderr)
        return 1

    out_dir = Path(args.dir)
    if out_dir.exists() and not out_dir.is_dir():
        print("错误：输出路径已存在且不是目录：%s" % args.dir, file=sys.stderr)
        return 1

    used = set()
    outputs = []

    front_lines = lines[:target_headings[0][2]]
    if any(line.strip() for line in front_lines):
        outputs.append(("_front.md", "前置部分", _block_content(front_lines)))

    section_info = []
    for pos, (_, title, start) in enumerate(target_headings):
        end = target_headings[pos + 1][2] if pos + 1 < len(target_headings) else len(lines)
        fname = _unique_filename(title, used)
        outputs.append((fname, title, _block_content(lines[start:end])))
        section_info.append((title, fname))

    if args.index:
        index_lines = ["# 目录", ""]
        if outputs and outputs[0][0] == "_front.md":
            index_lines.append("- [前置部分](_front.md)")
        for title, fname in section_info:
            index_lines.append("- [%s](%s)" % (title, fname))
        outputs.append(("index.md", "目录", "\n".join(index_lines) + "\n"))

    if not args.overwrite:
        existing = [name for name, _, _ in outputs if (out_dir / name).exists()]
        if existing:
            print("错误：目标文件已存在，未覆盖（使用 --overwrite 可覆盖）：%s"
                  % "、".join(existing), file=sys.stderr)
            return 1

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, _, content in outputs:
            (out_dir / name).write_text(content, encoding="utf-8")
    except OSError as exc:
        print("错误：写入输出目录失败：%s（%s）" % (args.dir, exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
