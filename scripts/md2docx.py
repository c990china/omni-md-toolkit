# -*- coding: utf-8 -*-
"""Markdown -> Word (.docx)（基于 python-docx，不新增重依赖）。

支持：
  - 标题层级 -> Heading 样式；段落；粗体/斜体/行内代码；链接文字
  - 有序/无序列表（支持嵌套）
  - GFM 表格 -> Word 表格（Table Grid）
  - 围栏代码块 -> 等宽字体段落（灰底）
  - 引用块 -> 带底纹/缩进的段落
  - 本地图片插入（宽度自适应页面可用宽度）

中文字体：正文默认宋体、标题默认黑体；可用 --font 更换正文字体。

用法：
  python scripts/md2docx.py "a.md"                     # -> a.docx
  python scripts/md2docx.py "a.md" -o "out.docx"
  python scripts/md2docx.py "a.md" --font "微软雅黑"
"""
import os
import re
import sys
import argparse

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from docx import Document
from docx.shared import Pt
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.image.image import Image as DocxImage

# ---------------------------------------------------------------- 常量

CJK_RE = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*([^\s`]*)\s*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
HR_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
LIST_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")
IMAGE_LINE_RE = re.compile(r"^\s*!\[([^\]]*)\]\(([^)]+)\)\s*$")

CODE_FONT = "Consolas"
DEFAULT_BODY_FONT = "宋体"
DEFAULT_HEADING_FONT = "黑体"


# ---------------------------------------------------------------- 样式辅助

def _set_style_font(style, name):
    style.font.name = name
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)
    rfonts.set(qn("w:eastAsia"), name)


def _set_run_font(run, name):
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:eastAsia"), name)


def _shade_paragraph(paragraph, fill):
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    ppr.append(shd)


def _init_styles(doc, body_font, heading_font):
    _set_style_font(doc.styles["Normal"], body_font)
    doc.styles["Normal"].font.size = Pt(11)
    for level in range(1, 7):
        try:
            style = doc.styles["Heading %d" % level]
        except KeyError:
            continue
        _set_style_font(style, heading_font)


def _list_style(doc, level, ordered):
    base = "List Number" if ordered else "List Bullet"
    if level <= 1:
        name = base
    else:
        name = "%s %d" % (base, min(level, 3))
    try:
        doc.styles[name]
        return name
    except KeyError:
        return base


# ---------------------------------------------------------------- 行内渲染

def _find_closing(s, marker, start):
    return s.find(marker, start)


def add_inline(paragraph, text):
    """把 Markdown 行内语法写入 paragraph 的 runs。"""
    buf = []

    def flush():
        if buf:
            run = paragraph.add_run("".join(buf))
            buf.clear()
            return run
        return None

    def add_run(content, bold=False, italic=False, code=False,
                underline=False, color=None):
        run = paragraph.add_run(content)
        if bold:
            run.bold = True
        if italic:
            run.italic = True
        if underline:
            run.underline = True
        if code:
            _set_run_font(run, CODE_FONT)
            run.font.color.rgb = None
        if color is not None:
            run.font.color.rgb = color
        return run

    i = 0
    n = len(text)
    while i < n:
        c = text[i]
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
                add_run(code, code=True)
                i = end + len(ticks)
                continue
        if c == "!" and i + 1 < n and text[i + 1] == "[":
            m = re.match(r"!\[([^\]]*)\]\(((?:[^()]|\([^()]*\))+?)\)", text[i:])
            if m:
                flush()
                add_run("[图片: %s]" % m.group(1))
                i += m.end()
                continue
        if c == "[":
            m = re.match(r"\[([^\]]+)\]\(((?:[^()]|\([^()]*\))+?)\)", text[i:])
            if m:
                flush()
                # 链接只保留文字（蓝色下划线），不引入外部超链接关系复杂度
                run = paragraph.add_run(m.group(1))
                run.underline = True
                run.font.color.rgb = None
                i += m.end()
                continue
        if text.startswith("**", i) or text.startswith("__", i):
            marker = text[i:i + 2]
            end = _find_closing(text, marker, i + 2)
            if end > i + 2:
                flush()
                inner = text[i + 2:end]
                # 粗体内部可能是纯文本或含行内代码
                _add_styled_segment(paragraph, inner, bold=True)
                i = end + 2
                continue
        if c in ("*", "_"):
            if c == "_" and i > 0 and text[i - 1].isalnum():
                buf.append(c)
                i += 1
                continue
            end = _find_closing(text, c, i + 1)
            if end > i + 1 and not text.startswith(c * 2, end):
                flush()
                _add_styled_segment(paragraph, text[i + 1:end], italic=True)
                i = end + 1
                continue
        if c == "\\" and i + 1 < n and not text[i + 1].isalnum():
            buf.append(text[i + 1])
            i += 2
            continue
        buf.append(c)
        i += 1
    flush()


def _add_styled_segment(paragraph, text, bold=False, italic=False):
    """处理粗体/斜体内部可能嵌有行内代码的简单情形。"""
    parts = re.split(r"(`[^`]*`)", text)
    for part in parts:
        if not part:
            continue
        if part.startswith("`") and part.endswith("`") and len(part) >= 2:
            run = paragraph.add_run(part[1:-1])
            _set_run_font(run, CODE_FONT)
        else:
            run = paragraph.add_run(part)
        if bold:
            run.bold = True
        if italic:
            run.italic = True


# ---------------------------------------------------------------- 块级解析

def _join_paragraph(lines):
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
    if QUOTE_RE.match(line) or LIST_RE.match(line) or IMAGE_LINE_RE.match(line):
        return True
    if "|" in line and i + 1 < len(lines) and TABLE_SEP_RE.match(lines[i + 1]):
        return True
    return False


def _split_row(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _add_table(doc, lines, i):
    header = _split_row(lines[i])
    rows = []
    j = i + 2
    while j < len(lines) and lines[j].strip() and "|" in lines[j]:
        rows.append(_split_row(lines[j]))
        j += 1
    cols = max(len(header), *(len(r) for r in rows)) if rows else len(header)
    cols = max(cols, 1)
    table = doc.add_table(rows=1 + len(rows), cols=cols)
    table.style = "Table Grid"
    for c in range(cols):
        cell = table.cell(0, c)
        text = header[c] if c < len(header) else ""
        p = cell.paragraphs[0]
        add_inline(p, text)
        for run in p.runs:
            run.bold = True
    for r_idx, row in enumerate(rows, start=1):
        for c in range(cols):
            text = row[c] if c < len(row) else ""
            add_inline(table.cell(r_idx, c).paragraphs[0], text)
    return j


def _add_list(doc, lines, i):
    n = len(lines)
    first = LIST_RE.match(lines[i])
    base_indent = len(first.group(1).expandtabs(4))
    stack = [base_indent]
    j = i
    while j < n:
        m = LIST_RE.match(lines[j])
        if not m:
            break
        ind = len(m.group(1).expandtabs(4))
        if ind < base_indent:
            break
        while len(stack) > 1 and ind < stack[-1]:
            stack.pop()
        if ind > stack[-1]:
            stack.append(ind)
        level = len(stack)
        ordered = bool(re.match(r"\d", m.group(2)))
        style = _list_style(doc, level, ordered)
        p = doc.add_paragraph(style=style)
        add_inline(p, m.group(3).strip())
        j += 1
    return j


def _available_width(doc):
    section = doc.sections[-1]
    return section.page_width - section.left_margin - section.right_margin


def _add_image(doc, alt, target, base_dir):
    target = target.strip()
    tm = re.match(r'^(\S+)\s+"([^"]*)"$', target)
    if tm:
        target = tm.group(1)
    if target.startswith(("http://", "https://", "//")):
        p = doc.add_paragraph()
        p.add_run("[远程图片未下载: %s]" % (alt or target))
        return
    path = target if os.path.isabs(target) else os.path.join(base_dir, target)
    if not os.path.isfile(path):
        p = doc.add_paragraph()
        p.add_run("[图片缺失: %s]" % (alt or target))
        return
    max_width = _available_width(doc)
    width = max_width
    try:
        img = DocxImage.from_file(path)
        natural = img.width
        if natural and natural > 0:
            width = min(max_width, natural)
    except Exception:
        width = max_width
    p = doc.add_paragraph()
    run = p.add_run()
    try:
        run.add_picture(path, width=width)
    except Exception:
        p.add_run("[图片无法插入: %s]" % (alt or target))


def _add_code_block(doc, code_lines):
    p = doc.add_paragraph()
    _shade_paragraph(p, "F2F2F2")
    p.paragraph_format.left_indent = Pt(12)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    if not code_lines:
        return
    for idx, line in enumerate(code_lines):
        run = p.add_run(line)
        _set_run_font(run, CODE_FONT)
        run.font.size = Pt(9)
        if idx < len(code_lines) - 1:
            run.add_break()
    for run in p.runs:
        _set_run_font(run, CODE_FONT)
        run.font.size = Pt(9)


def _add_quote(doc, quote_lines):
    p = doc.add_paragraph()
    _shade_paragraph(p, "F2F2F2")
    p.paragraph_format.left_indent = Pt(18)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    add_inline(p, _join_paragraph(quote_lines))


def build_document(md_text, base_dir=".", body_font=DEFAULT_BODY_FONT,
                   heading_font=DEFAULT_HEADING_FONT):
    """把 Markdown 文本渲染为 python-docx Document 对象。"""
    doc = Document()
    _init_styles(doc, body_font, heading_font)
    lines = md_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    n = len(lines)
    i = 0
    first_h1 = None

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        fence = FENCE_RE.match(line)
        if fence:
            marker = fence.group(2)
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
            _add_code_block(doc, code_lines)
            i = j
            continue

        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            raw = heading.group(2)
            if level == 1 and first_h1 is None:
                first_h1 = re.sub(r"[*_`]", "", raw).strip()
            style = "Heading %d" % min(level, 6)
            p = doc.add_paragraph(style=style)
            add_inline(p, raw)
            i += 1
            continue

        if HR_RE.match(line):
            p = doc.add_paragraph()
            ppr = p._p.get_or_add_pPr()
            pbdr = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "6")
            bottom.set(qn("w:space"), "1")
            bottom.set(qn("w:color"), "auto")
            pbdr.append(bottom)
            ppr.append(pbdr)
            i += 1
            continue

        if "|" in line and i + 1 < n and TABLE_SEP_RE.match(lines[i + 1]):
            i = _add_table(doc, lines, i)
            continue

        img = IMAGE_LINE_RE.match(line)
        if img:
            _add_image(doc, img.group(1), img.group(2), base_dir)
            i += 1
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
            _add_quote(doc, quote_lines)
            i = j
            continue

        if LIST_RE.match(line):
            j = _add_list(doc, lines, i)
            i = j if j > i else i + 1
            continue

        para_lines = [line]
        j = i + 1
        while j < n and lines[j].strip() and not _is_block_start(lines, j):
            para_lines.append(lines[j])
            j += 1
        p = doc.add_paragraph()
        add_inline(p, _join_paragraph(para_lines))
        i = j

    if first_h1:
        doc.core_properties.title = first_h1
    return doc


# ---------------------------------------------------------------- 入口

def read_markdown(path):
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


def convert_file(input_path, output_path=None, font=DEFAULT_BODY_FONT):
    content = read_markdown(input_path)
    base_dir = os.path.dirname(os.path.abspath(input_path))
    doc = build_document(content, base_dir=base_dir, body_font=font)
    out = output_path or (os.path.splitext(input_path)[0] + ".docx")
    try:
        doc.save(out)
    except OSError as e:
        raise ValueError("无法写入输出文件：%s（%s）" % (out, e)) from e
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Markdown -> Word (.docx)，基于 python-docx")
    ap.add_argument("input", help="输入 .md 文件")
    ap.add_argument("-o", "--output", default=None, help="输出 .docx（默认与输入同名）")
    ap.add_argument("--font", default=DEFAULT_BODY_FONT,
                    help="正文字体（默认：宋体；标题固定黑体）")
    a = ap.parse_args(argv)

    try:
        out = convert_file(a.input, output_path=a.output, font=a.font)
    except ValueError as e:
        sys.stderr.write("[错误] %s\n" % e)
        return 1
    except Exception as e:
        sys.stderr.write("[错误] 转换失败：%s\n" % e)
        return 1
    sys.stderr.write("[完成] 已生成 DOCX：%s\n" % os.path.abspath(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
