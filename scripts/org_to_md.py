# -*- coding: utf-8 -*-
"""Org-mode (.org) -> Markdown（纯标准库，常用子集）。

支持：``* / ** / ***`` 标题（最多 6 级）、列表 ``-``/``+``/``1.``、
``#+BEGIN_SRC python … #+END_SRC`` 代码块、``[[link][desc]]`` 与
``[[file:img.png]]`` 图片、Org 表格 -> GFM、粗体 ``*x*`` / 斜体 ``/x/`` /
代码 ``~x~`` 或 ``=x=``、``#+TITLE:``/``#+AUTHOR:``/``#+DATE:`` 元数据转
YAML frontmatter（``--frontmatter`` 默认开启，``--no-frontmatter`` 关闭）、
``#+BEGIN_QUOTE`` / ``#+BEGIN_EXAMPLE``。

用法：

    python scripts/org_to_md.py <in.org> [-o out.md] [--json] [--no-frontmatter]
"""
import argparse
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def die(msg):
    print("错误：%s" % msg, file=sys.stderr)
    return 1


def read_source(path):
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法解码文件（既非 UTF-8 也非 GBK）")


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp")

_HEADING_RE = re.compile(r"^(\*+)\s+(.*)$")
_UL_RE = re.compile(r"^(\s*)([-+])\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_BEGIN_RE = re.compile(r"^#\+(BEGIN_SRC|BEGIN_QUOTE|BEGIN_EXAMPLE)\b(.*)$", re.IGNORECASE)
_META_RE = re.compile(r"^#\+([A-Za-z0-9_]+):\s?(.*)$")
_END_RE = re.compile(r"^#\+END_(SRC|QUOTE|EXAMPLE)\b", re.IGNORECASE)
_TABLE_SEP_RE = re.compile(r"^\s*\|[-+\s|:]*\|\s*$")


def _fence_for(content):
    fence = "```"
    while fence in content:
        fence += "`"
    return fence


def _is_image_target(target):
    path = target[5:] if target.startswith("file:") else target
    path = path.split("?", 1)[0].split("#", 1)[0]
    return path.lower().endswith(IMAGE_EXTS)


def _inline(text):
    protected = []

    def stash(value):
        protected.append(value)
        return "\x00%d\x00" % (len(protected) - 1)

    def code_tilde(m):
        return stash("`%s`" % m.group(1))

    def code_eq(m):
        return stash("`%s`" % m.group(1))

    text = re.sub(r"(?<!~)~([^~\n]+)~(?!~)", code_tilde, text)
    text = re.sub(r"(?<![A-Za-z0-9_=])=([^=\s\n](?:[^=\n]*?[^=\s\n])?)=(?![A-Za-z0-9_=])",
                  code_eq, text)

    def link(m):
        target = m.group(1).strip()
        desc = (m.group(2) or "").strip()
        if _is_image_target(target):
            path = target[5:] if target.startswith("file:") else target
            alt = desc if desc else os.path.basename(path.split("?", 1)[0])
            return stash("![%s](%s)" % (alt, path))
        label = desc if desc else target
        return stash("[%s](%s)" % (label, target))

    text = re.sub(r"\[\[([^\[\]\n]+)\](?:\[([^\[\]\n]*)\])?\]", link, text)

    text = re.sub(r"(?<![A-Za-z0-9_*])\*([^*\n]+)\*(?![A-Za-z0-9_*])",
                  lambda m: "**%s**" % m.group(1), text)
    text = re.sub(r"(?<![A-Za-z0-9_/])/([^/\n]+)/(?![A-Za-z0-9_/])",
                  lambda m: "*%s*" % m.group(1), text)

    for idx in range(len(protected) - 1, -1, -1):
        text = text.replace("\x00%d\x00" % idx, protected[idx])
    return text


def _parse_org_row(line):
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [c.strip() for c in stripped.split("|")]


def _is_sep_row(line):
    stripped = line.strip()
    return "-" in stripped and bool(_TABLE_SEP_RE.match(stripped))


def _make_gfm_table(rows):
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    norm = []
    for row in rows:
        cells = list(row)
        if len(cells) < width:
            cells += [""] * (width - len(cells))
        norm.append(cells)
    header = norm[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    for row in norm[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _yaml_quote(value):
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % escaped


def convert(text, frontmatter=True):
    """Org 文本 -> (markdown, meta)。"""
    lines = text.splitlines()
    blocks = []
    para = []
    list_lines = []
    table_rows = []
    meta = {}
    state = None

    def flush_para():
        if para:
            chunk = "\n".join(para).strip()
            para.clear()
            if chunk:
                blocks.append(_inline(chunk))

    def flush_list():
        if list_lines:
            blocks.append("\n".join(list_lines))
            list_lines.clear()

    def flush_table():
        if table_rows:
            blocks.append(_make_gfm_table(table_rows))
            table_rows.clear()

    def flush_all():
        flush_para()
        flush_list()
        flush_table()

    for line in lines:
        stripped = line.strip()

        if state is not None:
            kind = state["kind"]
            if _END_RE.match(stripped):
                end_kind = _END_RE.match(stripped).group(1).upper()
                if end_kind == kind:
                    if kind == "SRC":
                        content = "\n".join(state["lines"])
                        fence = _fence_for(content)
                        blocks.append("%s%s\n%s\n%s" % (fence, state["lang"], content, fence))
                    elif kind == "QUOTE":
                        blocks.append("\n".join(state["lines"]))
                    else:
                        content = "\n".join(state["lines"])
                        fence = _fence_for(content)
                        blocks.append("%stext\n%s\n%s" % (fence, content, fence))
                    state = None
                    continue
            if kind == "QUOTE":
                state["lines"].append("> " + line if stripped else ">")
            else:
                state["lines"].append(line)
            continue

        if not stripped:
            flush_all()
            continue

        m = _BEGIN_RE.match(stripped)
        if m:
            flush_all()
            kind = m.group(1).upper()[6:]
            rest = m.group(2).strip()
            if kind == "SRC":
                tokens = rest.split()
                lang = tokens[0] if tokens else ""
                state = {"kind": "SRC", "lang": lang, "lines": []}
            elif kind == "QUOTE":
                state = {"kind": "QUOTE", "lines": []}
            else:
                state = {"kind": "EXAMPLE", "lines": []}
            continue

        if _END_RE.match(stripped):
            continue

        m = _META_RE.match(stripped)
        if m:
            key = m.group(1).lower()
            if key in ("title", "author", "date"):
                meta[key] = m.group(2).strip()
            continue

        if stripped.startswith("# "):
            continue

        m = _HEADING_RE.match(stripped)
        if m:
            flush_all()
            level = min(len(m.group(1)), 6)
            blocks.append("%s %s" % ("#" * level, _inline(m.group(2).strip())))
            continue

        if stripped.startswith("|"):
            flush_para()
            flush_list()
            if not _is_sep_row(stripped):
                table_rows.append([_inline(c) for c in _parse_org_row(stripped)])
            continue

        flush_table()

        raw = line.rstrip()
        m = _UL_RE.match(raw)
        if m:
            flush_para()
            list_lines.append("%s- %s" % (m.group(1), _inline(m.group(3))))
            continue

        m = _OL_RE.match(raw)
        if m:
            flush_para()
            list_lines.append("%s%s. %s" % (m.group(1), m.group(2), _inline(m.group(3))))
            continue

        flush_list()
        para.append(line.rstrip())

    flush_all()
    if state is not None:
        kind = state["kind"]
        if kind == "SRC":
            content = "\n".join(state["lines"])
            fence = _fence_for(content)
            blocks.append("%s%s\n%s\n%s" % (fence, state["lang"], content, fence))
        elif kind == "QUOTE":
            blocks.append("\n".join(state["lines"]))
        else:
            content = "\n".join(state["lines"])
            fence = _fence_for(content)
            blocks.append("%stext\n%s\n%s" % (fence, content, fence))

    body_parts = [b for b in blocks if b.strip()]
    if frontmatter and meta:
        fm_lines = ["---"]
        for key in ("title", "author", "date"):
            if key in meta:
                fm_lines.append("%s: %s" % (key, _yaml_quote(meta[key])))
        fm_lines.append("---")
        body_parts.insert(0, "\n".join(fm_lines))

    md = "\n\n".join(body_parts).strip() + "\n" if body_parts else ""
    return md, meta


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="org_to_md",
        description="Org-mode (.org) -> Markdown（常用子集，纯标准库）")
    ap.add_argument("input", help="输入 .org 文件")
    ap.add_argument("-o", "--output", default=None, help="输出 .md 文件（默认写到 stdout）")
    ap.add_argument("--frontmatter", action="store_true", default=True,
                    help="把 #+TITLE/AUTHOR/DATE 转成 YAML frontmatter（默认开启）")
    ap.add_argument("--no-frontmatter", action="store_false", dest="frontmatter",
                    help="关闭 YAML frontmatter")
    ap.add_argument("--json", action="store_true", help="输出 JSON: {markdown, meta}")
    args = ap.parse_args(argv)

    src = args.input
    if not os.path.exists(src):
        return die("文件不存在：%s" % src)
    if not os.path.isfile(src):
        return die("不是文件：%s" % src)

    try:
        text = read_source(src)
        md, meta = convert(text, frontmatter=args.frontmatter)
    except Exception as e:
        return die("转换失败：%s" % e)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(md)
        except Exception as e:
            return die("写入失败：%s" % e)

    if args.json:
        print(json.dumps({"markdown": md, "meta": meta}, ensure_ascii=False))
    elif args.output:
        print("已输出：%s" % args.output)
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
