# -*- coding: utf-8 -*-
"""Markdown -> 自包含单文件 HTML（纯标准库，不引入新依赖）。

实现一个精简的 CommonMark 子集渲染器：
  - 标题（# ~ ######）、段落、粗体/斜体/行内代码、围栏代码块（带语言 class）
  - 有序/无序列表（支持嵌套）、引用块、分隔线、链接、图片
  - GFM 表格
  - 自动生成目录（按 h2/h3）、内嵌响应式 <style>（中文字体友好）

图片默认按相对路径原样引用；加 --embed-images 时把本地图片内联为 base64 data URI。

用法：
  python scripts/md2html.py "a.md"                      # -> a.html
  python scripts/md2html.py "a.md" -o "out.html"
  python scripts/md2html.py "a.md" --no-toc --embed-images --css extra.css --title "标题"
"""
import os
import re
import sys
import html
import base64
import argparse

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ---------------------------------------------------------------- 常量

CJK_RE = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*([^\s`]*)\s*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
HR_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
LIST_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")

MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
}

DEFAULT_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  max-width: 860px;
  margin: 0 auto;
  padding: 32px 20px 64px;
  color: #24292f;
  background: #fff;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
    "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC", sans-serif;
  font-size: 16px;
  line-height: 1.75;
  word-wrap: break-word;
}
h1, h2, h3, h4, h5, h6 { line-height: 1.35; margin: 1.6em 0 0.6em; font-weight: 600; }
h1 { font-size: 1.9em; border-bottom: 1px solid #e5e7eb; padding-bottom: 0.3em; }
h2 { font-size: 1.5em; border-bottom: 1px solid #eef0f2; padding-bottom: 0.25em; }
h3 { font-size: 1.25em; }
h4, h5, h6 { font-size: 1.05em; }
p { margin: 0.8em 0; }
a { color: #0969da; text-decoration: none; }
a:hover { text-decoration: underline; }
code, pre {
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, "Microsoft YaHei Mono", monospace;
}
code {
  padding: 0.15em 0.35em;
  border-radius: 4px;
  background: #f3f4f6;
  font-size: 0.9em;
}
pre {
  padding: 14px 16px;
  border-radius: 8px;
  background: #f6f8fa;
  overflow-x: auto;
  line-height: 1.55;
  font-size: 0.9em;
}
pre code { padding: 0; background: transparent; }
blockquote {
  margin: 1em 0;
  padding: 0.4em 1em;
  border-left: 4px solid #d0d7de;
  color: #57606a;
  background: #fafbfc;
}
table { border-collapse: collapse; width: 100%; margin: 1em 0; display: block; overflow-x: auto; }
th, td { border: 1px solid #d0d7de; padding: 8px 12px; text-align: left; vertical-align: top; }
th { background: #f6f8fa; font-weight: 600; }
img { max-width: 100%; height: auto; border-radius: 4px; }
hr { border: 0; border-top: 1px solid #d0d7de; margin: 2em 0; }
ul, ol { padding-left: 1.6em; }
li { margin: 0.25em 0; }
nav.toc {
  margin: 1em 0 2em;
  padding: 12px 18px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  background: #fafbfc;
}
nav.toc .toc-title { margin: 0 0 0.4em; font-weight: 600; font-size: 1.05em; }
nav.toc ul { list-style: none; padding-left: 0; margin: 0; }
nav.toc li.toc-3 { padding-left: 1.2em; }
nav.toc a { color: #24292f; }
@media (max-width: 640px) { body { padding: 20px 14px 48px; font-size: 15px; } }
"""


# ---------------------------------------------------------------- 行内渲染

def escape_text(s):
    return html.escape(s, quote=False)


def escape_attr(s):
    return html.escape(s, quote=True)


def plain_inline(text):
    """从 Markdown 行内文本粗略提取纯文本（用于标题 slug / 默认标题）。"""
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = s.replace("`", "")
    s = re.sub(r"(\*\*|__|\*|_)", "", s)
    return s.strip()


def slugify(text):
    s = plain_inline(text).lower()
    s = re.sub(r"[^\w\u4e00-\u9fff\- ]+", "", s)
    s = re.sub(r"\s+", "-", s).strip("-")
    return s or "section"


def embed_image(src, base_dir):
    """把本地图片路径转成 base64 data URI；远程/缺失路径原样返回。"""
    if not src or src.startswith(("http://", "https://", "data:", "//")):
        return src
    path = src if os.path.isabs(src) else os.path.join(base_dir, src)
    if not os.path.isfile(path):
        return src
    ext = os.path.splitext(path)[1].lower()
    mime = MIME_BY_EXT.get(ext)
    if not mime:
        return src
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return src
    return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii"))


def _find_closing(s, marker, start):
    """从 start 起找成对的闭合标记，返回索引；找不到返回 -1。"""
    idx = s.find(marker, start)
    return idx


def render_inline(text, ctx):
    """渲染行内语法；ctx 含 base_dir / embed_images。"""
    out = []
    buf = []

    def flush():
        if buf:
            out.append(escape_text("".join(buf)))
            buf.clear()

    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        # 行内代码
        if c == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            ticks = text[i:j]
            end = _find_closing(text, ticks, j)
            if end != -1:
                flush()
                code = text[j:end]
                if len(code) > 1 and code.startswith(" ") and code.endswith(" "):
                    code = code[1:-1]
                out.append("<code>%s</code>" % escape_text(code))
                i = end + len(ticks)
                continue
        # 图片 ![alt](src "title")
        if c == "!" and i + 1 < n and text[i + 1] == "[":
            m = re.match(r"!\[([^\]]*)\]\(((?:[^()]|\([^()]*\))+?)\)", text[i:])
            if m:
                flush()
                alt = m.group(1)
                target = m.group(2).strip()
                title = ""
                tm = re.match(r'^(\S+)\s+"([^"]*)"$', target)
                if tm:
                    target, title = tm.group(1), tm.group(2)
                src = embed_image(target, ctx["base_dir"]) if ctx["embed_images"] else target
                title_attr = ' title="%s"' % escape_attr(title) if title else ""
                out.append('<img src="%s" alt="%s"%s>' % (
                    escape_attr(src), escape_attr(alt), title_attr))
                i += m.end()
                continue
        # 链接 [text](url "title")
        if c == "[":
            m = re.match(r"\[([^\]]+)\]\(((?:[^()]|\([^()]*\))+?)\)", text[i:])
            if m:
                flush()
                label = render_inline(m.group(1), ctx)
                target = m.group(2).strip()
                title = ""
                tm = re.match(r'^(\S+)\s+"([^"]*)"$', target)
                if tm:
                    target, title = tm.group(1), tm.group(2)
                title_attr = ' title="%s"' % escape_attr(title) if title else ""
                out.append('<a href="%s"%s>%s</a>' % (
                    escape_attr(target), title_attr, label))
                i += m.end()
                continue
        # 粗体 ** / __
        if text.startswith("**", i) or text.startswith("__", i):
            marker = text[i:i + 2]
            end = _find_closing(text, marker, i + 2)
            if end > i + 2:
                flush()
                out.append("<strong>%s</strong>" % render_inline(text[i + 2:end], ctx))
                i = end + 2
                continue
        # 斜体 * / _
        if c in ("*", "_"):
            if c == "_" and i > 0 and text[i - 1].isalnum():
                buf.append(c)
                i += 1
                continue
            end = _find_closing(text, c, i + 1)
            if end > i + 1 and not text.startswith(c * 2, end):
                flush()
                out.append("<em>%s</em>" % render_inline(text[i + 1:end], ctx))
                i = end + 1
                continue
        # 反斜杠转义
        if c == "\\" and i + 1 < n and not text[i + 1].isalnum():
            buf.append(text[i + 1])
            i += 2
            continue
        buf.append(c)
        i += 1
    flush()
    return "".join(out)


# ---------------------------------------------------------------- 块级渲染

def _join_paragraph(lines):
    """软换行合并：中文/全角字符相邻时不补空格，其余补一个空格。"""
    out = ""
    for line in lines:
        piece = line.strip()
        if not out:
            out = piece
            continue
        if CJK_RE.match(out[-1]) or (piece and CJK_RE.match(piece[0])):
            out += piece
        else:
            out += " " + piece
    return out


def _is_block_start(lines, i):
    line = lines[i]
    if FENCE_RE.match(line) or HEADING_RE.match(line) or HR_RE.match(line):
        return True
    if QUOTE_RE.match(line) or LIST_RE.match(line):
        return True
    if "|" in line and i + 1 < len(lines) and TABLE_SEP_RE.match(lines[i + 1]):
        return True
    return False


def _parse_table(lines, i):
    def split_row(line):
        s = line.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|"):
            s = s[:-1]
        return [c.strip() for c in s.split("|")]

    header = split_row(lines[i])
    aligns = []
    sep_cells = split_row(lines[i + 1])
    for cell in sep_cells[:len(header)]:
        c = cell.strip()
        if c.startswith(":") and c.endswith(":"):
            aligns.append("center")
        elif c.endswith(":"):
            aligns.append("right")
        elif c.startswith(":"):
            aligns.append("left")
        else:
            aligns.append("")
    rows = []
    j = i + 2
    while j < len(lines) and lines[j].strip() and "|" in lines[j]:
        rows.append(split_row(lines[j]))
        j += 1
    return header, aligns, rows, j


def _render_table(header, aligns, rows, ctx):
    cols = len(header)

    def style_attr(col):
        if col < len(aligns) and aligns[col]:
            return ' style="text-align:%s"' % aligns[col]
        return ""

    parts = ['<table>', "<thead>", "<tr>"]
    for idx, cell in enumerate(header):
        parts.append("<th%s>%s</th>" % (style_attr(idx), render_inline(cell, ctx)))
    parts += ["</tr>", "</thead>", "<tbody>"]
    for row in rows:
        parts.append("<tr>")
        for idx in range(cols):
            cell = row[idx] if idx < len(row) else ""
            parts.append("<td%s>%s</td>" % (style_attr(idx), render_inline(cell, ctx)))
        parts.append("</tr>")
    parts += ["</tbody>", "</table>"]
    return "\n".join(parts)


def _render_list(lines, i, ctx):
    """递归渲染一个列表块，返回 (html, next_index)。支持嵌套。"""
    n = len(lines)

    def parse_level(start, indent):
        ordered = None
        items = []
        j = start
        while j < n:
            m = LIST_RE.match(lines[j])
            if not m:
                break
            ind = len(m.group(1).expandtabs(4))
            if ind < indent:
                break
            if ind > indent:
                if not items:
                    break
                child, j = parse_level(j, ind)
                items[-1]["children"].append(child)
                continue
            cur_ordered = bool(re.match(r"\d", m.group(2)))
            if ordered is None:
                ordered = cur_ordered
            if cur_ordered != ordered:
                break
            items.append({
                "text": render_inline(m.group(3).strip(), ctx),
                "children": [],
            })
            j += 1
        if ordered is None:
            return "", start
        tag = "ol" if ordered else "ul"
        parts = ["<%s>" % tag]
        for item in items:
            parts.append("<li>%s%s</li>" % (item["text"], "".join(item["children"])))
        parts.append("</%s>" % tag)
        return "\n".join(parts), j

    first = LIST_RE.match(lines[i])
    base_indent = len(first.group(1).expandtabs(4))
    return parse_level(i, base_indent)


def render_document(md_text, base_dir=".", embed_images=False, toc=True,
                    title=None, extra_css=None):
    """渲染完整 HTML，可追加自定义 CSS。"""
    body_html, headings = render_markdown_body(
        md_text, base_dir=base_dir, embed_images=embed_images, toc=toc)
    if title is None:
        title = headings.get("h1") or "Markdown 文档"
    doc = (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>%s</title>\n"
        "<style>\n%s\n%s\n</style>\n"
        "</head>\n"
        "<body>\n%s\n</body>\n"
        "</html>\n"
    ) % (escape_text(title), DEFAULT_CSS, extra_css or "", body_html)
    return doc


def render_markdown_body(text, base_dir=".", embed_images=False, toc=True):
    """渲染 body 内容与 meta（供 render_document 使用）。"""
    ctx = {"base_dir": base_dir or ".", "embed_images": bool(embed_images)}
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    n = len(lines)
    body = []
    headings = []
    slug_count = {}
    first_h1 = None
    i = 0

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        fence = FENCE_RE.match(line)
        if fence:
            marker, lang = fence.group(2), fence.group(3)
            fence_char = marker[0]
            min_len = len(marker)
            code_lines = []
            j = i + 1
            while j < n:
                close = re.match(r"^\s*(%s{%d,})\s*$" % (re.escape(fence_char), min_len),
                                 lines[j])
                if close:
                    j += 1
                    break
                code_lines.append(lines[j])
                j += 1
            cls = ' class="language-%s"' % escape_attr(lang) if lang else ""
            body.append("<pre><code%s>%s</code></pre>" % (
                cls, escape_text("\n".join(code_lines))))
            i = j
            continue

        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            raw = heading.group(2)
            plain = plain_inline(raw)
            slug = slugify(raw)
            if slug in slug_count:
                slug_count[slug] += 1
                slug = "%s-%d" % (slug, slug_count[slug])
            else:
                slug_count[slug] = 0
            if level == 1 and first_h1 is None:
                first_h1 = plain
            headings.append((level, slug, plain))
            body.append('<h%d id="%s">%s</h%d>' % (
                level, escape_attr(slug), render_inline(raw, ctx), level))
            i += 1
            continue

        if HR_RE.match(line):
            body.append("<hr>")
            i += 1
            continue

        if "|" in line and i + 1 < n and TABLE_SEP_RE.match(lines[i + 1]):
            header, aligns, rows, j = _parse_table(lines, i)
            body.append(_render_table(header, aligns, rows, ctx))
            i = j
            continue

        if QUOTE_RE.match(line):
            quote_lines = []
            j = i
            while j < n:
                qm = QUOTE_RE.match(lines[j])
                if not qm:
                    break
                quote_lines.append(qm.group(1))
                j += 1
            inner = _render_fragment("\n".join(quote_lines), ctx)
            body.append("<blockquote>\n%s\n</blockquote>" % inner.strip())
            i = j
            continue

        if LIST_RE.match(line):
            list_html, j = _render_list(lines, i, ctx)
            body.append(list_html)
            i = j if j > i else i + 1
            continue

        para_lines = [line]
        j = i + 1
        while j < n and lines[j].strip() and not _is_block_start(lines, j):
            para_lines.append(lines[j])
            j += 1
        body.append("<p>%s</p>" % render_inline(_join_paragraph(para_lines), ctx))
        i = j

    toc_entries = [(lvl, slug, txt) for lvl, slug, txt in headings if lvl in (2, 3)]
    toc_html = ""
    if toc and toc_entries:
        items = []
        for lvl, slug, txt in toc_entries:
            items.append('<li class="toc-%d"><a href="#%s">%s</a></li>' % (
                lvl, escape_attr(slug), escape_text(txt)))
        toc_html = ('<nav class="toc">\n<p class="toc-title">目录</p>\n<ul>\n%s\n</ul>\n</nav>'
                    % "\n".join(items))

    body_html = (toc_html + "\n" if toc_html else "") + "\n".join(body)
    return body_html, {"h1": first_h1, "headings": headings}


def _render_fragment(text, ctx):
    """渲染任意 Markdown 片段为 body 内层（用于引用块）。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    n = len(lines)
    body = []
    i = 0
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            raw = heading.group(2)
            body.append("<h%d>%s</h%d>" % (
                level, render_inline(raw, ctx), level))
            i += 1
            continue
        if HR_RE.match(line):
            body.append("<hr>")
            i += 1
            continue
        if LIST_RE.match(line):
            list_html, j = _render_list(lines, i, ctx)
            body.append(list_html)
            i = j if j > i else i + 1
            continue
        para_lines = [line]
        j = i + 1
        while j < n and lines[j].strip() and not _is_block_start(lines, j):
            para_lines.append(lines[j])
            j += 1
        body.append("<p>%s</p>" % render_inline(_join_paragraph(para_lines), ctx))
        i = j
    return "\n".join(body)


# ---------------------------------------------------------------- 入口

def read_markdown(path):
    """读取 Markdown；空文件/非法 UTF-8 抛 ValueError（带中文说明）。"""
    if not os.path.isfile(path):
        raise ValueError("输入文件不存在：%s" % path)
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ValueError("无法读取输入文件：%s（%s）" % (path, e)) from e
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ValueError("输入文件不是有效的 UTF-8 文本：%s" % path) from e
    if not content.strip():
        raise ValueError("输入文件是空文件：%s" % path)
    return content


def convert_file(input_path, output_path=None, title=None, toc=True,
                 embed_images=False, css_path=None):
    """转换单个 md 文件到 HTML，返回输出路径。"""
    content = read_markdown(input_path)
    extra_css = None
    if css_path:
        if not os.path.isfile(css_path):
            raise ValueError("CSS 文件不存在：%s" % css_path)
        try:
            with open(css_path, encoding="utf-8") as f:
                extra_css = f.read()
        except (OSError, UnicodeDecodeError) as e:
            raise ValueError("无法读取 CSS 文件：%s（%s）" % (css_path, e)) from e
    base_dir = os.path.dirname(os.path.abspath(input_path))
    doc = render_document(
        content, base_dir=base_dir, embed_images=embed_images,
        toc=toc, title=title, extra_css=extra_css)
    out = output_path or (os.path.splitext(input_path)[0] + ".html")
    try:
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(doc)
    except OSError as e:
        raise ValueError("无法写入输出文件：%s（%s）" % (out, e)) from e
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Markdown -> 自包含单文件 HTML（纯标准库，无外部依赖）")
    ap.add_argument("input", help="输入 .md 文件")
    ap.add_argument("-o", "--output", default=None, help="输出 .html（默认与输入同名）")
    ap.add_argument("--title", default=None, help="HTML 标题（默认取首个 H1 或文件名）")
    ap.add_argument("--toc", dest="toc", action="store_true", default=True,
                    help="自动生成目录（默认开启，按 h2/h3）")
    ap.add_argument("--no-toc", dest="toc", action="store_false",
                    help="不生成目录")
    ap.add_argument("--embed-images", action="store_true",
                    help="把本地图片内联为 base64 data URI")
    ap.add_argument("--css", default=None, help="追加自定义 CSS 文件内容")
    a = ap.parse_args(argv)

    try:
        out = convert_file(
            a.input, output_path=a.output, title=a.title, toc=a.toc,
            embed_images=a.embed_images, css_path=a.css)
    except ValueError as e:
        sys.stderr.write("[错误] %s\n" % e)
        return 1
    except Exception as e:      # 兜底：不把 traceback 直出给用户
        sys.stderr.write("[错误] 转换失败：%s\n" % e)
        return 1
    sys.stderr.write("[完成] 已生成 HTML：%s\n" % os.path.abspath(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
