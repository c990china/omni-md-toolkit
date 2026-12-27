# -*- coding: utf-8 -*-
"""HTML → Markdown 转换脚本（纯标准库，基于 html.parser，不依赖 bs4 / lxml）。

用法：
  python scripts/html_to_md.py page.html                  # 输出到 stdout
  python scripts/html_to_md.py page.html -o page.md       # 写出到文件
  python scripts/html_to_md.py - < page.html              # 从 stdin 读取
  python scripts/html_to_md.py page.html --main-only      # 只输出正文（去导航/页脚等）
  python scripts/html_to_md.py page.html --base-url https://example.com/a/   # 相对链接转绝对
  python scripts/html_to_md.py page.html --no-images      # 去掉图片

退出码：
  0 成功      1 运行错误（文件不存在 / 无法解码等）

依赖：仅标准库。
"""
import os
import re
import sys
import argparse
from html.parser import HTMLParser
from urllib.parse import urljoin

try:
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

ALWAYS_SKIP = {
    "script", "style", "noscript", "template", "svg", "iframe",
    "head", "title", "meta", "link", "base",
}

EXCLUDE_MAIN = {
    "script", "style", "nav", "footer", "header", "aside", "form",
    "iframe", "noscript", "svg", "template",
}

BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "header", "footer", "aside",
    "nav", "ul", "ol", "li", "table", "pre", "blockquote", "h1", "h2",
    "h3", "h4", "h5", "h6", "hr", "dl", "dt", "dd", "figure", "figcaption",
    "address", "form", "fieldset", "details", "summary", "center", "body",
    "html", "#root",
}

HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

BLOCK_CLOSES_P = {
    "p", "div", "section", "article", "main", "ul", "ol", "table", "pre",
    "blockquote", "hr", "dl", "h1", "h2", "h3", "h4", "h5", "h6", "header",
    "footer", "aside", "nav", "form", "figure",
}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag, attrs=None, parent=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []
        self.parent = parent


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]

    def _close_open(self, tag, stop_tags):
        for i in range(len(self.stack) - 1, 0, -1):
            cur = self.stack[i].tag
            if cur == tag:
                del self.stack[i:]
                return
            if cur in stop_tags:
                return

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in BLOCK_CLOSES_P:
            self._close_open("p", {"div", "section", "article", "main", "td", "th", "li", "blockquote"})
        if tag == "li":
            self._close_open("li", {"ul", "ol"})
        elif tag in ("dt", "dd"):
            self._close_open("dt", {"dl"})
            self._close_open("dd", {"dl"})
        elif tag in ("td", "th"):
            self._close_open("td", {"tr", "table"})
            self._close_open("th", {"tr", "table"})
        elif tag == "tr":
            self._close_open("tr", {"table"})
        node = Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        node = Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if data:
            self.stack[-1].children.append(data)

    def handle_comment(self, data):
        return


def parse_html(text):
    builder = _TreeBuilder()
    builder.feed(text)
    builder.close()
    return builder.root


# ---------------------------------------------------------------- 正文抽取

def _excluded(node, skip_tags):
    return isinstance(node, Node) and node.tag in skip_tags


def _content_len(node, skip_tags):
    """估算节点正文长度：排除 skip 标签，并扣除链接内文字（导航/菜单通常全是链接）。"""
    total = 0
    for child in node.children:
        if isinstance(child, str):
            total += len(child.strip())
        elif _excluded(child, skip_tags):
            continue
        elif child.tag == "a":
            continue
        else:
            total += _content_len(child, skip_tags)
    return total


def _visible_tag_count(node, skip_tags):
    count = 0
    for child in node.children:
        if isinstance(child, Node) and not _excluded(child, skip_tags):
            count += 1 + _visible_tag_count(child, skip_tags)
    return count


def pick_main(root):
    """按文本密度挑正文主容器：正文越长、标签越少得分越高；同分取更深者。"""
    candidates = {"html", "body", "main", "article", "section", "div", "td", "center"}
    skip = EXCLUDE_MAIN | ALWAYS_SKIP
    best_node = root
    best_score = -1.0
    best_depth = 0

    def walk(node, depth, in_skip):
        nonlocal best_node, best_score, best_depth
        for child in node.children:
            if not isinstance(child, Node):
                continue
            if child.tag in skip:
                continue
            d = depth + 1
            if child.tag in candidates:
                content = _content_len(child, skip)
                tags = _visible_tag_count(child, skip)
                score = content / (1.0 + 0.1 * tags)
                if score > best_score or (score == best_score and d > best_depth):
                    best_node, best_score, best_depth = child, score, d
            walk(child, d, in_skip)

    walk(root, 0, False)
    if best_score <= 0:
        return root
    return best_node


# ---------------------------------------------------------------- 渲染器

class Renderer:
    def __init__(self, base_url=None, images=True, links=True, main_only=False):
        self.base_url = base_url
        self.images = images
        self.links = links
        self.main_only = main_only
        self.skip_tags = set(ALWAYS_SKIP)
        if main_only:
            self.skip_tags |= EXCLUDE_MAIN

    # ---- URL / 文本工具 ----

    def resolve_url(self, url):
        url = (url or "").strip()
        if not url:
            return ""
        if url.startswith(("#", "data:", "mailto:", "javascript:")):
            return url
        if self.base_url:
            return urljoin(self.base_url, url)
        return url

    @staticmethod
    def _text(data):
        return re.sub(r"\s+", " ", data)

    def _raw_text(self, node):
        parts = []
        for child in node.children:
            if isinstance(child, str):
                parts.append(child)
            else:
                parts.append(self._raw_text(child))
        return "".join(parts)

    # ---- 行内 ----

    def render_inline_children(self, node):
        parts = []
        for child in node.children:
            if isinstance(child, str):
                parts.append(self._text(child))
            elif isinstance(child, Node):
                parts.append(self.render_inline(child))
        return "".join(parts)

    def render_inline(self, node):
        tag = node.tag
        if tag in self.skip_tags:
            return ""
        if tag == "br":
            return "  \n"
        if tag == "img":
            return self._render_img(node)
        if tag == "a":
            text = self.render_inline_children(node).strip()
            href = self.resolve_url(node.attrs.get("href"))
            if not self.links or not href or href.startswith("javascript:"):
                return text
            return "[%s](%s)" % (text or href, href)
        if tag in ("strong", "b"):
            inner = self.render_inline_children(node).strip()
            return "**%s**" % inner if inner else ""
        if tag in ("em", "i"):
            inner = self.render_inline_children(node).strip()
            return "*%s*" % inner if inner else ""
        if tag == "code":
            raw = self._raw_text(node)
            if not raw:
                return ""
            ticks = "`"
            while ticks in raw:
                ticks += "`"
            pad = " " if raw.startswith("`") or raw.endswith("`") else ""
            return "%s%s%s%s%s" % (ticks, pad, raw, pad, ticks)
        if tag == "pre":
            return self.render_pre(node)
        if tag in HEADING_TAGS:
            return self.render_block(node)
        return self.render_inline_children(node)

    def _render_img(self, node):
        if not self.images:
            return ""
        src = self.resolve_url(node.attrs.get("src"))
        alt = (node.attrs.get("alt") or "").strip()
        if not src:
            return alt
        return "![%s](%s)" % (alt.replace("]", "\\]"), src)

    # ---- 代码块 ----

    def _pre_lang(self, node):
        candidates = []
        if node.tag == "code":
            candidates.append(node.attrs.get("class") or "")
        for child in node.children:
            if isinstance(child, Node):
                if child.tag == "code":
                    candidates.insert(0, child.attrs.get("class") or "")
                candidates.append(child.attrs.get("class") or "")
        for cls in candidates:
            for token in cls.split():
                if token.startswith("language-"):
                    return token[len("language-"):]
                if token.startswith("lang-"):
                    return token[len("lang-"):]
        return ""

    def render_pre(self, node):
        lang = self._pre_lang(node)
        raw = self._raw_text(node)
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
        if raw.startswith("\n"):
            raw = raw[1:]
        raw = raw.rstrip("\n")
        fence = "```"
        while fence in raw:
            fence += "`"
        if raw:
            return "%s%s\n%s\n%s" % (fence, lang, raw, fence)
        return "%s%s\n%s" % (fence, lang, fence)

    # ---- 列表 ----

    def _render_list_item(self, li, marker, depth):
        indent = "    " * depth
        nested = []
        for child in li.children:
            if isinstance(child, Node) and child.tag in ("ul", "ol"):
                nested.append(self.render_list(child, depth + 1))
        body = self.render_container(li, skip_lists=True)
        cont = indent + " " * len(marker)
        lines = body.split("\n") if body else [""]
        out_lines = [indent + marker + lines[0].strip()]
        for ln in lines[1:]:
            out_lines.append((cont + ln.strip()) if ln.strip() else cont.rstrip())
        result = "\n".join(out_lines)
        if nested:
            result += "\n" + "\n".join(nested)
        return result

    def render_list(self, node, depth=0):
        ordered = node.tag == "ol"
        try:
            start = int(node.attrs.get("start", "1"))
        except (TypeError, ValueError):
            start = 1
        items = []
        idx = 0
        for child in node.children:
            if isinstance(child, Node) and child.tag == "li":
                marker = ("%d. " % (start + idx)) if ordered else "- "
                items.append(self._render_list_item(child, marker, depth))
                idx += 1
        if not items:
            return self.render_container(node)
        return "\n".join(items)

    # ---- 表格 ----

    def _collect_rows(self, node, rows):
        for child in node.children:
            if not isinstance(child, Node):
                continue
            if child.tag == "tr":
                rows.append(child)
            elif child.tag in ("thead", "tbody", "tfoot"):
                self._collect_rows(child, rows)

    @staticmethod
    def _cell_align(cell):
        align = (cell.attrs.get("align") or "").strip().lower()
        if not align:
            style = (cell.attrs.get("style") or "").lower()
            m = re.search(r"text-align\s*:\s*(left|center|right)", style)
            if m:
                align = m.group(1)
        if align not in ("left", "center", "right"):
            align = ""
        return align

    @staticmethod
    def _sep_cell(align):
        if align == "left":
            return ":---"
        if align == "center":
            return ":---:"
        if align == "right":
            return "---:"
        return "---"

    def render_table(self, node):
        tr_nodes = []
        self._collect_rows(node, tr_nodes)
        raw_rows = []
        aligns = []
        for tr in tr_nodes:
            cells = [c for c in tr.children if isinstance(c, Node) and c.tag in ("td", "th")]
            row = []
            row_aligns = []
            for c in cells:
                text = self.render_inline_children(c)
                text = re.sub(r"\s+", " ", text).strip()
                text = text.replace("|", "\\|").replace("\n", "<br>")
                try:
                    span = max(1, int(c.attrs.get("colspan", "1")))
                except (TypeError, ValueError):
                    span = 1
                row.append(text)
                row_aligns.append(self._cell_align(c))
                for _ in range(span - 1):
                    row.append("")
                    row_aligns.append(row_aligns[-1])
            if row:
                raw_rows.append(row)
                aligns.append(row_aligns)
        if not raw_rows:
            return ""
        ncol = max(len(r) for r in raw_rows)
        for r in raw_rows:
            while len(r) < ncol:
                r.append("")
        for a in aligns:
            while len(a) < ncol:
                a.append("")
        header = raw_rows[0]
        col_aligns = []
        for i in range(ncol):
            a = aligns[0][i]
            if not a:
                for r in range(1, len(aligns)):
                    if aligns[r][i]:
                        a = aligns[r][i]
                        break
            col_aligns.append(a)
        lines = ["| " + " | ".join(header) + " |",
                 "| " + " | ".join(self._sep_cell(a) for a in col_aligns) + " |"]
        for r in raw_rows[1:]:
            lines.append("| " + " | ".join(r) + " |")
        return "\n".join(lines)

    # ---- 定义列表 ----

    def render_dl(self, node):
        lines = []
        for child in node.children:
            if not isinstance(child, Node):
                continue
            if child.tag == "dt":
                text = self.render_inline_children(child).strip()
                if text:
                    lines.append("**%s**" % text)
            elif child.tag == "dd":
                text = self.render_container(child).replace("\n\n", "\n").strip()
                if text:
                    lines.append(": " + text.replace("\n", "\n  "))
        return "\n".join(lines)

    # ---- 块级 ----

    def render_block(self, node):
        tag = node.tag
        if tag in self.skip_tags:
            return ""
        if tag in HEADING_TAGS:
            level = int(tag[1])
            text = self.render_inline_children(node).strip()
            if not text:
                return ""
            return "%s %s" % ("#" * level, text)
        if tag == "p":
            return self.render_inline_children(node).strip()
        if tag == "pre":
            return self.render_pre(node)
        if tag == "hr":
            return "---"
        if tag in ("ul", "ol"):
            return self.render_list(node, 0)
        if tag == "li":
            return self._render_list_item(node, "- ", 0)
        if tag == "table":
            return self.render_table(node)
        if tag == "blockquote":
            inner = self.render_container(node)
            if not inner.strip():
                return ""
            lines = []
            for ln in inner.split("\n"):
                lines.append(("> " + ln) if ln.strip() else ">")
            return "\n".join(lines)
        if tag == "dl":
            return self.render_dl(node)
        if tag in ("dt", "dd"):
            return self.render_dl_from(node)
        if tag == "br":
            return ""
        return self.render_container(node)

    def render_dl_from(self, node):
        wrap = Node("dl")
        wrap.children = [node]
        return self.render_dl(wrap)

    def render_container(self, node, skip_lists=False):
        blocks = []
        buf = []

        def flush():
            if buf:
                s = "".join(buf).strip()
                buf.clear()
                if s:
                    blocks.append(s)

        for child in node.children:
            if isinstance(child, str):
                buf.append(self._text(child))
                continue
            if not isinstance(child, Node):
                continue
            if child.tag in self.skip_tags:
                continue
            if skip_lists and child.tag in ("ul", "ol"):
                continue
            if child.tag in BLOCK_TAGS:
                flush()
                b = self.render_block(child)
                if b and b.strip():
                    blocks.append(b.strip("\n"))
            else:
                buf.append(self.render_inline(child))
        flush()
        return "\n\n".join(blocks)

    def render(self, root):
        return self.render_container(root)


def html_to_md(text, main_only=False, base_url=None, images=True, links=True):
    root = parse_html(text)
    target = pick_main(root) if main_only else root
    renderer = Renderer(base_url=base_url, images=images, links=links, main_only=main_only)
    md = renderer.render(target)
    md = md.replace("\r\n", "\n").replace("\r", "\n")
    md = re.sub(r"\n{3,}", "\n\n", md)
    md = md.strip()
    if md:
        md += "\n"
    return md


# ---------------------------------------------------------------- 文件读写

def read_html_text(path):
    if path == "-":
        data = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read()
        if isinstance(data, bytes):
            return _decode_bytes(data, "<stdin>")
        return data
    with open(path, "rb") as f:
        raw = f.read()
    return _decode_bytes(raw, path)


def _decode_bytes(raw, name):
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法解码文件（已尝试 utf-8 / gbk）：%s" % name)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="HTML → Markdown 转换（纯标准库，支持正文抽取 / 相对链接转绝对）")
    ap.add_argument("input", help="本地 .html 文件，或 - 从 stdin 读取")
    ap.add_argument("-o", "--output", help="输出 .md 文件（默认写 stdout）")
    ap.add_argument("--main-only", action="store_true",
                    help="正文抽取：去掉导航/页脚/广告等，按文本密度挑主容器")
    ap.add_argument("--base-url", help="把相对 href/src 转成绝对 URL")
    ap.add_argument("--no-images", action="store_true", help="去掉图片")
    ap.add_argument("--keep-links", dest="keep_links", action="store_true", default=True,
                    help="保留链接（默认开启）")
    ap.add_argument("--no-links", dest="keep_links", action="store_false",
                    help="去掉链接语法，只保留链接文字")
    args = ap.parse_args(argv)

    if args.input != "-" and not os.path.isfile(args.input):
        sys.stderr.write("[错误] 文件不存在：%s\n" % args.input)
        return 1
    try:
        text = read_html_text(args.input)
    except (OSError, ValueError) as exc:
        sys.stderr.write("[错误] 读取失败：%s\n" % exc)
        return 1

    md = html_to_md(
        text,
        main_only=args.main_only,
        base_url=args.base_url,
        images=not args.no_images,
        links=args.keep_links,
    )
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8", newline="\n") as f:
                f.write(md)
        except OSError as exc:
            sys.stderr.write("[错误] 写入失败：%s\n" % exc)
            return 1
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
