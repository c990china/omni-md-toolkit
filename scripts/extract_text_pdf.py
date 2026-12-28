# -*- coding: utf-8 -*-
"""文本型 PDF 直取文字层转 Markdown（不渲染图片、不调用大模型）。

所属：omni-md-toolkit（scripts/extract_text_pdf.py）
特性支持：多栏布局（按 x 间隙分栏，再按列聚类）、项目符号（•/Ø/‣/▪/▸/▶/➢ 等）、
子弹点续行合并、编号标题分级、页码/页眉过滤、CID 清理、表格抽取（GFM 表格，
PyMuPDF find_tables 不可用时回退按列对齐纯文本表）、可按页码范围抽取、
扫描页提示（字符数低于阈值）。

适用：pdfplumber 提取 page.chars 占主导的"文本型" PDF。
判断逻辑见 classify()：chars==0 或字符数远小于图片数，判为扫描/图片型，应走 LLM 路线。

标题定级公式与 md_reorganizer.py 统一：编号段数 + 1（段数 = 用 '.' 分隔的段数）。
"""
import argparse
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

import pdfplumber

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None

# ---- 可调配置 ----
BODY_TOL = 3.0            # 同行 top 容差（pt）
COL_GAP = 47.0            # x 间隙大于此值视为分栏（同一扫描行内两栏的分界）
HEADER_RE = re.compile(r'^(\d+(?:\.\d+)*\.?\s)')         # 编号标题：1 / 1.1 / 3.4.1
BULLET_RE = re.compile(r'^[n•Ø‣▪▸▶➢]')                  # 项目符号
MARKER_RE = re.compile(r'^n\s*$')                       # 孤立的 n（误识别的 bullet 占位）
TERMINAL = ('。', '！', '？')                           # 句末标点：用于判断子弹点续行是否结束
PAGE_NUM = re.compile(r'^\s*[-–—]?\s*\d{1,3}\s*[-–—]?\s*$')   # 纯页码页脚（1-3 位）
DEFAULT_MIN_CHARS = 20   # 页面文本字符数低于此值判为「可能为扫描件」
# 常见 CID 映射（按需扩充；pdfplumber 自带 CMap 已能解大部分）
CID_MAP = {
    "(cid:188)": "（", "(cid:189)": "）", "(cid:190)": "—",
}

DECO_CHARS = '—–' + '\\' + '-·　'


class PDFError(Exception):
    """PDF 无法抽取时的干净错误（CLI 捕获后只打印一行提示，不抛栈）。"""


def strip_deco(t):
    return t.rstrip(DECO_CHARS + ' \t').rstrip()


def classify(pdf_path):
    """返回 ('text'|'scan', 明细字典)。"""
    with pdfplumber.open(pdf_path) as pdf:
        rows = [(len(p.chars), len(p.images)) for p in pdf.pages]
    n = len(rows)
    total_chars = sum(c for c, _ in rows)
    total_images = sum(im for _, im in rows)
    image_pages = sum(1 for c, im in rows if c == 0 or (im > 0 and c < 20))
    if total_chars == 0:
        return "scan", dict(total_chars=0, total_images=total_images, image_pages=image_pages, n=n)
    if image_pages >= max(1, n // 2):
        return "scan", dict(total_chars=total_chars, total_images=total_images, image_pages=image_pages, n=n)
    if total_images > 0 and total_chars < total_images:
        return "scan", dict(total_chars=total_chars, total_images=total_images, image_pages=image_pages, n=n)
    return "text", dict(total_chars=total_chars, total_images=total_images, image_pages=image_pages, n=n)


def clean(text):
    text = text.replace('　', ' ')
    return re.sub(r'\s+', ' ', text).strip()


def is_decorative(t):
    if re.fullmatch(r'[0-9]{1,4}', t):
        return True
    if len(t) <= 2 and re.fullmatch(r'[A-Za-z0-9]+', t):
        return True
    return False


def clean_cid(text):
    for k, v in CID_MAP.items():
        text = text.replace(k, v)
    return text


# ---------------------------------------------------------------- 纯函数：页码范围 / 扫描判定

def parse_page_range(spec, total_pages):
    """解析 ``1-3,7`` / ``2-`` / ``-3`` 形式的页码范围，返回升序去重页码列表。

    * 显式页码必须在 1..total_pages 内，越界/倒序/非数字抛 PDFError。
    * 开放区间 ``N-`` 取到末页，``-N`` 从首页取到 N（超过末页时截到末页）。
    * spec 为 None/空串表示全部页面。
    """
    if total_pages < 1:
        raise PDFError("PDF 没有页面（零页文档）")
    if spec is None or not str(spec).strip():
        return list(range(1, total_pages + 1))
    pages = set()
    for raw in str(spec).split(","):
        tok = raw.strip()
        if not tok:
            continue
        if "-" in tok:
            parts = tok.split("-")
            if len(parts) != 2:
                raise PDFError("页码范围格式非法: %s" % tok)
            a, b = parts[0].strip(), parts[1].strip()
            if not a and not b:
                raise PDFError("页码范围格式非法: %s" % tok)
            if not a:
                if not b.isdigit():
                    raise PDFError("页码范围格式非法: %s" % tok)
                start, end = 1, int(b)
                if end < 1:
                    raise PDFError("页码范围非法: %s" % tok)
                end = min(end, total_pages)
            elif not b:
                if not a.isdigit():
                    raise PDFError("页码范围格式非法: %s" % tok)
                start = int(a)
                if start < 1:
                    raise PDFError("页码范围非法: %s" % tok)
                if start > total_pages:
                    raise PDFError("页码越界: %d（共 %d 页）" % (start, total_pages))
                end = total_pages
            else:
                if not (a.isdigit() and b.isdigit()):
                    raise PDFError("页码范围格式非法: %s" % tok)
                start, end = int(a), int(b)
                if start < 1 or end < 1:
                    raise PDFError("页码范围非法: %s" % tok)
                if start > end:
                    raise PDFError("页码范围倒序: %s" % tok)
                if end > total_pages:
                    raise PDFError("页码越界: %d（共 %d 页）" % (end, total_pages))
            pages.update(range(start, end + 1))
        else:
            if not tok.isdigit():
                raise PDFError("页码范围格式非法: %s" % tok)
            n = int(tok)
            if n < 1 or n > total_pages:
                raise PDFError("页码越界: %d（共 %d 页）" % (n, total_pages))
            pages.add(n)
    if not pages:
        raise PDFError("页码范围为空")
    return sorted(pages)


def count_text_chars(text):
    """统计非空白字符数（扫描判定用）。"""
    return len(re.sub(r"\s+", "", text or ""))


def is_scan_page(text, min_chars=DEFAULT_MIN_CHARS):
    """页面文本字符数低于阈值即判为「可能为扫描件」。"""
    return count_text_chars(text) < min_chars


# ---------------------------------------------------------------- 表格抽取

def _gfm_cell(value):
    if value is None:
        return ""
    return clean(str(value)).replace("|", "\\|")


def format_gfm_table(rows):
    """把二维单元格列表格式化为 GFM 表格；无有效内容返回空串。"""
    if not rows:
        return ""
    cleaned = [[_gfm_cell(c) for c in row] for row in rows]
    cleaned = [r for r in cleaned if any(cell for cell in r)]
    if not cleaned:
        return ""
    ncols = max(len(r) for r in cleaned)
    if ncols == 0:
        return ""
    cleaned = [r + [""] * (ncols - len(r)) for r in cleaned]
    header = "| " + " | ".join(cleaned[0]) + " |"
    sep = "| " + " | ".join(["---"] * ncols) + " |"
    body = ["| " + " | ".join(r) + " |" for r in cleaned[1:]]
    return "\n".join([header, sep] + body)


def _extract_fitz_page_tables(fitz_page):
    """用 PyMuPDF page.find_tables() 抽表，返回 (items, failed)。

    items: [{'bbox': (x0,y0,x1,y1) | None, 'md': GFM 文本}]
    failed=True 表示 find_tables 不可用或调用失败，调用方应走纯文本回退。
    """
    if fitz_page is None:
        return [], True
    finder = getattr(fitz_page, "find_tables", None)
    if finder is None:
        return [], True
    try:
        found = finder()
        if found is None:
            return [], True
        tables = getattr(found, "tables", None)
        if tables is None:
            return [], True
        items = []
        for table in tables:
            md = format_gfm_table(table.extract())
            if not md:
                continue
            bbox = getattr(table, "bbox", None)
            items.append({
                "bbox": tuple(bbox) if bbox else None,
                "md": md,
            })
        return items, False
    except Exception:
        return [], True


def _fallback_tables_from_page(page, tol=BODY_TOL, colgap=COL_GAP):
    """无 find_tables 时的回退：按行/列（x 间隙）聚类，输出按列对齐的纯文本表。"""
    chars = page.chars
    if not chars:
        return []
    groups = {}
    for c in chars:
        groups.setdefault(round(c['top'] / tol), []).append(c)
    rows = []
    for key in sorted(groups):
        g = sorted(groups[key], key=lambda c: c['x0'])
        cells = [[g[0]]]
        for c in g[1:]:
            if c['x0'] - cells[-1][-1]['x1'] > colgap:
                cells.append([c])
            else:
                cells[-1].append(c)
        if len(cells) < 2:
            continue
        texts = [''.join(ch['text'] for ch in cell).strip() for cell in cells]
        if any(texts):
            rows.append((texts, cells))
    if len(rows) < 2:
        return []
    grid = [r[0] for r in rows]
    ncols = max(len(r) for r in grid)
    padded = [r + [''] * (ncols - len(r)) for r in grid]
    widths = [max(len(r[i]) for r in padded) for i in range(ncols)]
    lines = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(r)).rstrip() for r in padded]
    md = "```text\n" + "\n".join(lines) + "\n```"
    all_chars = [c for _, cells in rows for cell in cells for c in cell]
    bbox = (
        min(c['x0'] for c in all_chars),
        min(c['top'] for c in all_chars),
        max(c['x1'] for c in all_chars),
        max(c['bottom'] for c in all_chars),
    )
    return [{"bbox": bbox, "md": md}]


# ---------------------------------------------------------------- 行提取与版式处理

def _in_rect(c, rect):
    x = (c['x0'] + c['x1']) / 2.0
    y = (c['top'] + c['bottom']) / 2.0
    return rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]


def get_lines(page, tol=BODY_TOL, colgap=COL_GAP, exclude_rects=None):
    """按 top 分组、组内按 x 间隙分栏，返回行字典列表与正文字号。"""
    chars = page.chars
    if exclude_rects:
        chars = [c for c in chars if not any(_in_rect(c, r) for r in exclude_rects)]
    if not chars:
        return [], 12.0
    groups = {}
    for c in chars:
        groups.setdefault(round(c['top'] / tol), []).append(c)
    lines = []
    for key in sorted(groups):
        g = sorted(groups[key], key=lambda c: c['x0'])
        sub = [g[0]]
        for c in g[1:]:
            if c['x0'] - sub[-1]['x1'] > colgap:
                lines.append(sub)
                sub = [c]
            else:
                sub.append(c)
        lines.append(sub)
    out = []
    for sub in lines:
        sub = sorted(sub, key=lambda c: c['x0'])
        text = ''.join(ch['text'] for ch in sub).strip()
        if not text:
            continue
        x0 = min(ch['x0'] for ch in sub)
        top = min(ch['top'] for ch in sub)
        size = max(ch['size'] for ch in sub)
        bold = any(('Bold' in ch['fontname']) or ('Hei' in ch['fontname']) for ch in sub)
        out.append({'x0': x0, 'top': top, 'text': text, 'size': size, 'bold': bold})
    sizes = sorted(c['size'] for c in chars)
    base = sizes[len(sizes) // 2] if sizes else 12.0
    return out, base


def preprocess(lines, base):
    for ln in lines:
        t = clean(ln['text'])
        m = re.match(r'^(\d{1,3})(?=[一-鿿])', t)
        if m:
            t = t[m.end():]
            ln['size'] = base
        ln['ctext'] = t
        ln['marker'] = False
        if not t:
            ln['kind'] = 'skip'
            continue
        if PAGE_NUM.match(t):
            ln['kind'] = 'skip'
            continue
        if MARKER_RE.match(t):
            ln['kind'] = 'skip'
            ln['marker'] = True
            continue
        if is_decorative(t):
            ln['kind'] = 'skip'
            continue
        ln['kind'] = None


def cluster_columns(lines):
    text_lines = [ln for ln in lines if ln.get('ctext') and ln.get('kind') != 'table']
    xs = sorted(set(round(ln['x0']) for ln in text_lines))
    if not xs:
        for ln in lines:
            ln['col'] = 0
        return
    clusters = []
    cur = [xs[0]]
    for x in xs[1:]:
        if x - cur[-1] > 70:
            clusters.append(cur)
            cur = [x]
        else:
            cur.append(x)
    clusters.append(cur)
    centers = [sum(c) / len(c) for c in clusters]
    for ln in text_lines:
        rx = round(ln['x0'])
        best_i = min(range(len(centers)), key=lambda i: abs(centers[i] - rx))
        ln['col'] = best_i
    for ln in lines:
        if ln.get('kind') == 'table':
            rx = round(ln['x0'])
            ln['col'] = min(range(len(centers)), key=lambda i: abs(centers[i] - rx))


def terminated(buf):
    return buf['text'].rstrip().endswith(TERMINAL)


def flush(buf, out):
    if buf is None:
        return
    if buf['kind'] == 'bullet':
        out.append('- ' + buf['text'])
    else:
        out.append(buf['text'])


def process_column(col_lines, out):
    pending_marker = False
    for ln in col_lines:
        if ln['kind'] == 'table':
            continue
        if ln['kind'] == 'skip':
            if ln.get('marker'):
                pending_marker = True
            continue
        t = ln['ctext']
        if pending_marker:
            t2 = BULLET_RE.sub('', t, 1).strip()
            if t2:
                ln['kind'] = 'bullet'
                ln['ctext'] = t2
            else:
                ln['kind'] = 'skip'
            pending_marker = False
            continue
        if BULLET_RE.match(t):
            ln['kind'] = 'bullet'
            ln['ctext'] = BULLET_RE.sub('', t, 1).strip()
            continue
        if HEADER_RE.match(t):
            num = re.split(r'[.．\s]', t.strip())[0]
            seg = len(re.split(r'[.．]', num))
            ln['level'] = min(seg + 1, 6)
            ln['kind'] = 'heading'
            continue
        if ln['bold'] and len(t) <= 30:
            ln['kind'] = 'maybe_heading'
            ln['level'] = 1 if ln['size'] >= 24 else 3
            continue
        ln['kind'] = 'body'
    buf = None
    for ln in col_lines:
        k = ln['kind']
        t = ln['ctext']
        if k == 'skip':
            continue
        if k == 'table':
            flush(buf, out)
            buf = None
            out.append(t)
        elif k == 'heading':
            flush(buf, out)
            buf = None
            out.append('#' * ln['level'] + ' ' + strip_deco(t))
        elif k == 'maybe_heading':
            if buf is not None and buf['kind'] in ('body', 'bullet') and not terminated(buf):
                buf['text'] += t
            else:
                flush(buf, out)
                buf = None
                out.append('#' * ln['level'] + ' ' + strip_deco(t))
        elif k == 'bullet':
            flush(buf, out)
            buf = None
            buf = {'kind': 'bullet', 'text': t}
        else:
            if buf is None:
                buf = {'kind': 'body', 'text': t}
            else:
                buf['text'] += t
    flush(buf, out)


def postprocess_md(text):
    text = re.sub(r'([一-鿿])\.+', r'\1。', text)
    text = re.sub(r'([一-鿿]),([一-鿿])', r'\1，\2', text)
    text = re.sub(r'([一-鿿])\(', r'\1（', text)
    text = re.sub(r'\)([一-鿿])', r'）\1', text)
    return clean_cid(text)


# ---------------------------------------------------------------- PDF 打开与逐页抽取

def _open_fitz(pdf_path):
    """校验并打开 PDF（fitz 可用时），返回 doc 或 None。"""
    if not os.path.isfile(pdf_path):
        raise PDFError("找不到 PDF 文件: %s" % pdf_path)
    if os.path.getsize(pdf_path) == 0:
        raise PDFError("PDF 文件为空: %s" % pdf_path)
    if fitz is None:
        return None
    try:
        doc = fitz.open(pdf_path)
    except Exception as e:
        raise PDFError("无法打开 PDF（文件可能已损坏）: %s" % e)
    if doc.needs_pass or getattr(doc, "is_encrypted", False):
        doc.close()
        raise PDFError("PDF 已加密，无法抽取文本")
    if doc.page_count == 0:
        doc.close()
        raise PDFError("PDF 没有页面（零页文档）")
    return doc


def _extract_page_md(plumber_page, fitz_page, tables, layout, base_tol=BODY_TOL):
    table_items = []
    if tables:
        table_items, failed = _extract_fitz_page_tables(fitz_page)
        if failed:
            try:
                table_items = _fallback_tables_from_page(plumber_page)
            except Exception:
                table_items = []
    rects = [t["bbox"] for t in table_items if t.get("bbox")]
    lines, base = get_lines(plumber_page, tol=base_tol, exclude_rects=rects)
    preprocess(lines, base)
    for ti, item in enumerate(table_items):
        bbox = item.get("bbox")
        x0 = bbox[0] if bbox else 0.0
        top = bbox[1] if bbox else 1e9
        lines.append({
            'x0': x0, 'top': top, 'text': item["md"], 'size': base,
            'bold': False, 'ctext': item["md"], 'marker': False,
            'kind': 'table',
        })
    if layout:
        cluster_columns(lines)
    else:
        for ln in lines:
            ln['col'] = 0
    content = [ln for ln in lines if ln.get('ctext') or ln.get('kind') == 'table']
    if not content:
        return "", table_items
    cols = {}
    for ln in content:
        cols.setdefault(ln.get('col', 0), []).append(ln)
    page_out = []
    for ci in sorted(cols):
        col_lines = sorted(cols[ci], key=lambda l: (l['top'], l['x0']))
        process_column(col_lines, page_out)
        page_out.append('')
    body = '\n'.join(page_out).strip()
    body = postprocess_md(body)
    return body, table_items


def extract_pages(pdf_path, pages=None, tables=True, layout=True,
                  min_chars=DEFAULT_MIN_CHARS):
    """逐页抽取，返回 [{'page', 'text', 'tables', 'is_scan', 'chars'}]。

    * pages: 页码范围字符串（如 ``1-3,7``），None 表示全部。
    * tables: 是否抽表（find_tables 不可用时回退纯文本表）。
    * layout: True 自动按列聚类；False 强制单栏。
    * min_chars: 页面文本字符数低于此值标记 is_scan。
    """
    if min_chars is None:
        min_chars = DEFAULT_MIN_CHARS
    if min_chars < 0:
        raise PDFError("--min-chars 不能为负数")
    fitz_doc = _open_fitz(pdf_path)
    try:
        if fitz_doc is not None:
            total = fitz_doc.page_count
        else:
            try:
                with pdfplumber.open(pdf_path) as probe:
                    total = len(probe.pages)
            except Exception as e:
                raise PDFError("无法打开 PDF（文件可能已损坏或已加密）: %s" % e)
            if total == 0:
                raise PDFError("PDF 没有页面（零页文档）")
        selected = parse_page_range(pages, total)
        try:
            with pdfplumber.open(pdf_path) as pdf:
                if len(pdf.pages) == 0:
                    raise PDFError("PDF 没有页面（零页文档）")
                out_pages = []
                for pno in selected:
                    if pno > len(pdf.pages):
                        raise PDFError("页码越界: %d（共 %d 页）" % (pno, len(pdf.pages)))
                    plumber_page = pdf.pages[pno - 1]
                    fitz_page = None
                    if fitz_doc is not None:
                        fitz_page = fitz_doc.load_page(pno - 1)
                    raw_chars = count_text_chars(''.join(c['text'] for c in plumber_page.chars))
                    body, table_items = _extract_page_md(
                        plumber_page, fitz_page, tables, layout)
                    out_pages.append({
                        'page': pno,
                        'text': body,
                        'tables': [t["md"] for t in table_items],
                        'is_scan': raw_chars < min_chars,
                        'chars': raw_chars,
                    })
                return out_pages
        except PDFError:
            raise
        except Exception as e:
            raise PDFError("无法解析 PDF（文件可能已损坏）: %s" % e)
    finally:
        if fitz_doc is not None:
            fitz_doc.close()


def build_markdown(pages_out):
    md = []
    for item in pages_out:
        md.append('<!-- 第 %d 页 -->' % item['page'])
        if item.get('is_scan'):
            md.append('<!-- 可能为扫描件 -->')
        if item.get('text'):
            md.append(item['text'])
        md.append('')
    return '\n'.join(md).strip() + '\n'


def warn_scan_pages(pages_out, min_chars=DEFAULT_MIN_CHARS):
    scan_pages = [str(p['page']) for p in pages_out if p.get('is_scan')]
    if scan_pages:
        sys.stderr.write(
            "[提示] 第 %s 页文本字符数低于 %d，可能为扫描件；如需识别请改用 ocr_llm.py 并配置 OCR。\n"
            % (", ".join(scan_pages), min_chars))


def extract_text_to_markdown(pdf_path, pages=None, tables=True, layout=True,
                             min_chars=DEFAULT_MIN_CHARS):
    """直接提取文本型 PDF 返回 Markdown 文本字符串。"""
    pages_out = extract_pages(pdf_path, pages=pages, tables=tables,
                              layout=layout, min_chars=min_chars)
    warn_scan_pages(pages_out, min_chars)
    return build_markdown(pages_out)


def extract(pdf_path, out_path):
    text = extract_text_to_markdown(pdf_path)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(text)
    return len(text.splitlines())


USAGE = """用法: python extract_text_pdf.py <PDF> [-o 输出.md] [选项]

文本型 PDF 直取文字层转 Markdown（不渲染图片、不调用大模型）。
  缺省把 Markdown 写到 stdout；-o 指定文件才落盘。

选项:
  -o, --output FILE   写入指定 Markdown 文件（缺省写 stdout）
  --pages RANGE       页码范围，如 1-3,7；支持开放区间 2- / -3
  --tables            抽取表格为 GFM 表格（默认开启）
  --no-tables         关闭表格抽取
  --layout            检测双栏并按左栏→右栏输出（默认开启）
  --single-column     强制按单栏阅读顺序输出
  --min-chars N       页面文本字符数低于 N 标记「可能为扫描件」（默认 20）
  --json              输出 {"pages":[{"page","text","tables","is_scan"}]}
  -h, --help          显示本帮助

注意: 本脚本是**内部引擎**（由 convert.py 按 --pdf-engine extract_text 调用其函数），
     单独运行产出的 md **不会过版式自整理**；要交付请用 convert.py 或 pipeline.py。
"""


def build_parser():
    parser = argparse.ArgumentParser(
        prog="extract_text_pdf.py",
        description="文本型 PDF 直取文字层转 Markdown（表格、双栏阅读顺序、扫描页提示）。",
        epilog="本脚本是内部引擎，单独运行产出的 md 不会过版式自整理；要交付请用 convert.py 或 pipeline.py。",
    )
    parser.add_argument("pdf", help="输入 PDF 文件路径")
    parser.add_argument("output_pos", nargs="?", help="兼容旧用法的输出 .md 路径（等价 -o）")
    parser.add_argument("-o", "--output", help="输出 Markdown 文件（缺省写 stdout）")
    parser.add_argument("--pages", help="页码范围，如 1-3,7（支持 2- / -3 开放区间）")
    parser.add_argument("--min-chars", type=int, default=DEFAULT_MIN_CHARS,
                        help="页面文本字符数低于此值判为可能扫描件（默认 20）")
    parser.add_argument("--json", action="store_true",
                        help='输出 JSON: {"pages":[{"page","text","tables","is_scan"}]}')
    tg = parser.add_mutually_exclusive_group()
    tg.add_argument("--tables", dest="tables", action="store_true",
                    help="抽取表格为 GFM 表格（默认开启）")
    tg.add_argument("--no-tables", dest="tables", action="store_false",
                    help="关闭表格抽取")
    parser.set_defaults(tables=True)
    lg = parser.add_mutually_exclusive_group()
    lg.add_argument("--layout", dest="layout", action="store_true",
                    help="检测双栏并按左栏→右栏顺序输出（默认开启）")
    lg.add_argument("--single-column", dest="layout", action="store_false",
                    help="强制按单栏阅读顺序输出")
    parser.set_defaults(layout=True)
    return parser


def main(argv=None):
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        pages_out = extract_pages(
            args.pdf, pages=args.pages, tables=args.tables,
            layout=args.layout, min_chars=args.min_chars)
    except PDFError as e:
        sys.stderr.write("[错误] %s\n" % e)
        return 1
    warn_scan_pages(pages_out, args.min_chars)
    if args.json:
        payload = {
            "pages": [
                {"page": p["page"], "text": p["text"],
                 "tables": p["tables"], "is_scan": p["is_scan"]}
                for p in pages_out
            ]
        }
        output = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    else:
        output = build_markdown(pages_out)
    out_path = args.output or args.output_pos
    if out_path:
        try:
            with open(out_path, 'w', encoding='utf-8') as f:
                f.write(output)
        except OSError as e:
            sys.stderr.write("[错误] 写入输出失败: %s\n" % e)
            return 1
        print("已提取: %s (%d 页)" % (out_path, len(pages_out)))
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
