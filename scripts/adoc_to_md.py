# -*- coding: utf-8 -*-
"""AsciiDoc (.adoc) -> Markdown（纯标准库，常用子集）。

支持：标题 ``= / == / ===``、段落、无序/有序列表（``*`` / ``**`` / ``.``）、
``[source,python]`` + ``----`` 代码块、链接 ``url[text]``、图片
``image::path[alt]``、表格 ``|===`` -> GFM、引用 ``____`` -> ``>``、
粗体 ``*x*`` / 斜体 ``_x_`` / 行内代码 / 字面 ``+x+``。
跳过 ``:toc:`` 等属性行与 ``//`` 注释。

用法：

    python scripts/adoc_to_md.py <in.adoc> [-o out.md] [--json]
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


_HEADING_RE = re.compile(r"^(=+)\s+(.*)$")
_SOURCE_RE = re.compile(r"^\[source(?:,([^\]\s]+))?[^\]]*\]$")
_ATTR_LINE_RE = re.compile(r"^:[A-Za-z0-9_][A-Za-z0-9_-]*:")
_IMAGE_BLOCK_RE = re.compile(r"^image::([^\s\[\]]+)\[([^\]]*)\]$")
_UL_RE = re.compile(r"^(\s*)(\*+)\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\.+)\s+(.*)$")
_CODE_FENCE_RE = re.compile(r"^-{4,}$")
_QUOTE_FENCE_RE = re.compile(r"^_{4,}$")


def _fence_for(content):
    fence = "```"
    while fence in content:
        fence += "`"
    return fence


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


def _inline(text):
    protected = []

    def stash(value):
        protected.append(value)
        return "\x00%d\x00" % (len(protected) - 1)

    def replace(m):
        return stash(m.group(0))

    text = re.sub(r"`[^`\n]+`", replace, text)

    def literal(m):
        return stash("`%s`" % m.group(1))

    text = re.sub(r"(?<![A-Za-z0-9+])\+([^+\n]+)\+(?![A-Za-z0-9+])", literal, text)

    def image(m):
        return stash("![%s](%s)" % (m.group(2), m.group(1)))

    text = re.sub(r"image:([^\s\[\]]+)\[([^\]]*)\]", image, text)

    def link(m):
        label = m.group(2) if m.group(2) else m.group(1)
        return stash("[%s](%s)" % (label, m.group(1)))

    text = re.sub(r"(?:link:)?(https?://[^\s\[\]<>]+)\[([^\]]*)\]", link, text)

    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", lambda m: "**%s**" % m.group(1), text)
    text = re.sub(r"(?<![A-Za-z0-9_])_([^_\n]+)_(?![A-Za-z0-9_])",
                  lambda m: "*%s*" % m.group(1), text)

    for idx in range(len(protected) - 1, -1, -1):
        text = text.replace("\x00%d\x00" % idx, protected[idx])
    return text


def _parse_table_row(line):
    parts = line.strip().split("|")
    if parts and parts[0].strip() == "":
        parts = parts[1:]
    if parts and parts[-1].strip() == "":
        parts = parts[:-1]
    return [p.strip() for p in parts]


def convert(text):
    """AsciiDoc 文本 -> Markdown 字符串。"""
    lines = text.splitlines()
    blocks = []
    para = []
    list_lines = []
    ol_counter = {}
    in_code = None
    in_quote = None
    in_table = None
    pending_source = None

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
        ol_counter.clear()

    def flush_table():
        nonlocal in_table
        if in_table is not None:
            if in_table:
                blocks.append(_make_gfm_table(in_table))
            in_table = None

    def flush_all():
        flush_para()
        flush_list()
        flush_table()

    for line in lines:
        stripped = line.strip()

        if in_code is not None:
            if _CODE_FENCE_RE.match(stripped):
                content = "\n".join(in_code["lines"])
                fence = _fence_for(content)
                lang = in_code["lang"]
                blocks.append("%s%s\n%s\n%s" % (fence, lang, content, fence))
                in_code = None
            else:
                in_code["lines"].append(line)
            continue

        if in_quote is not None:
            if _QUOTE_FENCE_RE.match(stripped):
                blocks.append("\n".join(in_quote))
                in_quote = None
            else:
                in_quote.append("> " + line if stripped else ">")
            continue

        if in_table is not None:
            if stripped == "|===":
                flush_table()
            elif stripped.startswith("|"):
                in_table.append([_inline(c) for c in _parse_table_row(stripped)])
            elif stripped:
                if in_table:
                    in_table[-1][-1] = (in_table[-1][-1] + " " + _inline(stripped)).strip()
            continue

        if not stripped:
            flush_all()
            continue

        if stripped.startswith("//"):
            continue

        if _ATTR_LINE_RE.match(stripped):
            continue

        m = _SOURCE_RE.match(stripped)
        if m:
            pending_source = m.group(1) or ""
            continue

        if stripped.startswith("[") and stripped.endswith("]"):
            pending_source = None
            continue

        m = _HEADING_RE.match(stripped)
        if m:
            flush_all()
            level = min(len(m.group(1)), 6)
            blocks.append("%s %s" % ("#" * level, _inline(m.group(2).strip())))
            continue

        if _CODE_FENCE_RE.match(stripped):
            flush_all()
            in_code = {"lang": pending_source or "", "lines": []}
            pending_source = None
            continue

        if _QUOTE_FENCE_RE.match(stripped):
            flush_all()
            in_quote = []
            continue

        if stripped == "|===":
            flush_all()
            in_table = []
            continue

        m = _IMAGE_BLOCK_RE.match(stripped)
        if m:
            flush_all()
            blocks.append("![%s](%s)" % (m.group(2), m.group(1)))
            continue

        m = _UL_RE.match(stripped)
        if m:
            flush_para()
            flush_table()
            if pending_source is not None:
                pending_source = None
            depth = len(m.group(2))
            list_lines.append("%s- %s" % ("  " * (depth - 1), _inline(m.group(3))))
            ol_counter.clear()
            continue

        m = _OL_RE.match(stripped)
        if m:
            flush_para()
            flush_table()
            depth = len(m.group(2))
            ol_counter[depth] = ol_counter.get(depth, 0) + 1
            for k in list(ol_counter):
                if k > depth:
                    del ol_counter[k]
            list_lines.append("%s%d. %s" % ("  " * (depth - 1), ol_counter[depth],
                                            _inline(m.group(3))))
            continue

        pending_source = None
        flush_list()
        flush_table()
        para.append(line.rstrip())

    flush_all()
    if in_code is not None:
        content = "\n".join(in_code["lines"])
        fence = _fence_for(content)
        blocks.append("%s%s\n%s\n%s" % (fence, in_code["lang"], content, fence))
    if in_quote is not None:
        blocks.append("\n".join(in_quote))

    return "\n\n".join(b for b in blocks if b.strip()).strip() + "\n" if blocks else ""


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="adoc_to_md",
        description="AsciiDoc (.adoc) -> Markdown（常用子集，纯标准库）")
    ap.add_argument("input", help="输入 .adoc 文件")
    ap.add_argument("-o", "--output", default=None, help="输出 .md 文件（默认写到 stdout）")
    ap.add_argument("--json", action="store_true", help="输出 JSON: {markdown, meta}")
    args = ap.parse_args(argv)

    src = args.input
    if not os.path.exists(src):
        return die("文件不存在：%s" % src)
    if not os.path.isfile(src):
        return die("不是文件：%s" % src)

    try:
        text = read_source(src)
        md = convert(text)
    except Exception as e:
        return die("转换失败：%s" % e)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(md)
        except Exception as e:
            return die("写入失败：%s" % e)

    if args.json:
        print(json.dumps({"markdown": md, "meta": {}}, ensure_ascii=False))
    elif args.output:
        print("已输出：%s" % args.output)
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
