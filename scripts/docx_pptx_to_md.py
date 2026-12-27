# -*- coding: utf-8 -*-
"""DOCX / PPTX -> Markdown：按原文顺序输出文本与图片，图片原位内联嵌入。

特点：
  - 保留实际换行：块（段落/文本框/图片）之间空一行；段落内文本原样。
  - PPTX 同一文本框内的各段落（列表项）逐段输出、段间空一行，不合并成一段，
    避免整理器把相邻列表项粘连（如「要点一要点二」）。
  - 图片内联：从文档抽取到 assets_<stem>/，按出现顺序命名，紧跟所在段落/形状插入。
  - DOCX 标题据样式(Heading/标题)转为 #；合并单元格（gridSpan/vMerge）还原；
    支持脚注/尾注、批注、修订、超链接、图片 alt、列表层级；
  - PPTX 幻灯片内表格转 GFM 表格、图片 alt、演讲者备注（可用 --no-notes 关闭）、
    可按 --slide-range 选页。
依赖：python-docx, python-pptx
用法：
  python docx_pptx_to_md.py docx "a.docx"        # 默认输出与源文件同名的 a.md（已自整理）
  python docx_pptx_to_md.py pptx "a.pptx" -o "a.md"
"""
import os, sys, io, re, argparse, zipfile
import xml.etree.ElementTree as ET
# 用 reconfigure 而不是替换 sys.stdout：替换出的 io.TextIOWrapper 被回收时会关闭底层缓冲，
# 导致后续输出报错（2026-12-19 起 md_reorganizer.py 也已统一改为 reconfigure）。
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

IMG_EXT = ("png", "jpg", "jpeg", "gif", "bmp", "webp")
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
HEADING_RE = re.compile(r"^(?:Heading|标题)\s*([1-6])", re.I)


def save_image(data, assets, stem, idx, ext):
    name = "%s_%02d.%s" % (stem, idx, ext if ext in IMG_EXT else "png")
    path = os.path.join(assets, name)
    os.makedirs(assets, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def rel(path, base):
    return os.path.relpath(path, base or ".").replace(os.sep, "/")


def _load_zip_xml(src, name):
    """从 OOXML 包里读取一个 XML 部件；不存在或损坏时返回 None。"""
    try:
        with zipfile.ZipFile(src) as z:
            data = z.read(name)
        return ET.fromstring(data)
    except Exception:
        return None


def _plain_text(el):
    parts = []
    for node in el.iter():
        if node.tag == "{%s}t" % W_NS:
            parts.append(node.text or "")
        elif node.tag in ("{%s}tab" % W_NS, "{%s}br" % W_NS, "{%s}cr" % W_NS):
            parts.append(" ")
    return re.sub(r" {2,}", " ", "".join(parts)).strip()


def _parse_note_defs(src, filename, tag):
    """读取 footnotes.xml / endnotes.xml：id -> 注释文本。"""
    root = _load_zip_xml(src, filename)
    out = {}
    if root is None:
        return out
    for note in root.findall("{%s}%s" % (W_NS, tag)):
        ntype = note.get("{%s}type" % W_NS)
        if ntype in ("separator", "continuationSeparator", "continuationNotice"):
            continue
        nid = note.get("{%s}id" % W_NS)
        if nid is None:
            continue
        paras = [_plain_text(p) for p in note.findall(".//{%s}p" % W_NS)]
        text = " ".join(t for t in paras if t)
        if text:
            out[nid] = text
    return out


def _parse_comments(src):
    """读取 comments.xml：id -> 批注文本。"""
    root = _load_zip_xml(src, "word/comments.xml")
    out = {}
    if root is None:
        return out
    for c in root.findall("{%s}comment" % W_NS):
        cid = c.get("{%s}id" % W_NS)
        if cid is None:
            continue
        paras = [_plain_text(p) for p in c.findall(".//{%s}p" % W_NS)]
        text = " ".join(t for t in paras if t)
        if text:
            out[cid] = text
    return out


def _para_text(p_element, qn, ctx=None):
    """段落文本：按文档顺序抽取，支持超链接 / 脚注尾注 / 批注锚点 / 修订。"""
    parts = []

    def walk(el, out):
        tag = el.tag
        if tag in (qn("w:del"), qn("w:moveFrom")):
            if ctx is not None:
                ctx["revisions"] = True
            return
        if tag in (qn("w:ins"), qn("w:moveTo")):
            if ctx is not None:
                ctx["revisions"] = True
            for ch in el:
                walk(ch, out)
            return
        if tag == qn("w:delText"):
            return
        if tag == qn("w:t"):
            out.append(el.text or "")
            return
        if tag in (qn("w:br"), qn("w:cr")):
            out.append(" ")
            return
        if tag == qn("w:tab"):
            out.append(" ")
            return
        if tag == qn("w:hyperlink"):
            rid = el.get(qn("r:id"))
            url = ""
            if ctx is not None and rid:
                try:
                    url = ctx["d"].part.rels[rid].target_ref or ""
                except Exception:
                    url = ""
            inner = []
            for ch in el:
                walk(ch, inner)
            label = "".join(inner).strip()
            if url:
                out.append("[%s](%s)" % (label or url, url))
            else:
                out.append(label)
            return
        if tag in (qn("w:footnoteReference"), qn("w:endnoteReference")):
            nid = el.get(qn("w:id"))
            if ctx is not None:
                n = ctx["next_note"]
                ctx["next_note"] += 1
                kind = "footnote" if tag == qn("w:footnoteReference") else "endnote"
                ctx["note_refs"].append((n, kind, nid))
                out.append("[^%d]" % n)
            return
        if tag in (qn("w:commentRangeStart"), qn("w:commentReference")):
            cid = el.get(qn("w:id"))
            if ctx is not None and cid and cid not in ctx["para_comments"]:
                ctx["para_comments"].append(cid)
            return
        if tag in (qn("w:pPr"), qn("w:rPr")):
            return
        for ch in el:
            walk(ch, out)

    for ch in p_element:
        walk(ch, parts)
    return re.sub(r" {2,}", " ", "".join(parts)).strip()


def _heading_level(style):
    style = (style or "").strip()
    m = HEADING_RE.match(style)
    if m:
        return int(m.group(1))
    if style.startswith("Heading") or style.startswith("标题"):
        return 1
    return 0


def _list_level(p_element, qn):
    pPr = p_element.find(qn("w:pPr"))
    if pPr is None:
        return None
    numPr = pPr.find(qn("w:numPr"))
    if numPr is None:
        return None
    ilvl = numPr.find(qn("w:ilvl"))
    try:
        lvl = int(ilvl.get(qn("w:val"), "0")) if ilvl is not None else 0
    except (TypeError, ValueError):
        lvl = 0
    return max(0, lvl)


def _blip_alt(blip, qn):
    """从 blip 所在的 wp:inline/wp:anchor 里找 docPr 的 descr（图片 alt）。"""
    node = blip
    while node is not None:
        if node.tag in (qn("wp:inline"), qn("wp:anchor")):
            dp = node.find(".//" + qn("wp:docPr"))
            if dp is not None:
                return (dp.get("descr") or "").strip()
            break
        node = node.getparent()
    return ""


def _cell_text(tc, qn):
    paras = [_para_text(p, qn) for p in tc.findall(qn("w:p"))]
    return re.sub(r" {2,}", " ", " ".join(t for t in paras if t)).strip()


def _docx_table_rows(tbl, qn):
    """按 OOXML 还原合并单元格：gridSpan 横向重复列值，vMerge 续接行留空占位。"""
    rows = []
    for tr in tbl.findall(qn("w:tr")):
        cells = []
        for tc in tr.findall(qn("w:tc")):
            tcPr = tc.find(qn("w:tcPr"))
            span = 1
            vmerge = None
            if tcPr is not None:
                gs = tcPr.find(qn("w:gridSpan"))
                if gs is not None:
                    try:
                        span = max(1, int(gs.get(qn("w:val"), "1")))
                    except (TypeError, ValueError):
                        span = 1
                vm = tcPr.find(qn("w:vMerge"))
                if vm is not None:
                    vmerge = "restart" if vm.get(qn("w:val")) == "restart" else "continue"
            text = _cell_text(tc, qn)
            if vmerge == "continue":
                cells.extend([""] * span)
            else:
                cells.extend([text] * span)
        rows.append(cells)
    return rows


def _render_gfm_table(rows):
    if not rows:
        return []
    ncol = max(len(r) for r in rows)
    if ncol == 0:
        return []

    def esc(s):
        return s.replace("|", "\\|")

    norm = [[esc(c) for c in (r + [""] * (ncol - len(r)))] for r in rows]
    out = ["| " + " | ".join(norm[0]) + " |",
           "|" + "|".join([" --- "] * ncol) + "|"]
    for r in norm[1:]:
        out.append("| " + " | ".join(r) + " |")
    return out


def convert_docx(src, assets, stem, with_comments=False, accept_revisions=False):
    import docx
    from docx.oxml.ns import qn
    from collections import Counter
    d = docx.Document(src)
    body = d.element.body
    SENT_END = "。！？.!?」』）】"
    PAGE_RE = re.compile(r"^.{0,6}第\s*\d+\s*页.{0,6}$")
    footnote_defs = _parse_note_defs(src, "word/footnotes.xml", "footnote")
    endnote_defs = _parse_note_defs(src, "word/endnotes.xml", "endnote")
    comment_map = _parse_comments(src) if with_comments else {}
    ctx = {"d": d, "next_note": 1, "note_refs": [], "revisions": False, "para_comments": []}
    # 第一遍：收集段落（文本 / 样式 / 图片 / 列表 / 批注）
    items = []
    idx = 0
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            para = docx.text.paragraph.Paragraph(child, d)
            ctx["para_comments"] = []
            text = _para_text(child, qn, ctx)
            style = (para.style.name if para.style else "") or ""
            lvl = _heading_level(style)
            is_heading = lvl > 0
            list_lvl = _list_level(child, qn)
            imgs = []
            for blip in child.iter(qn("a:blip")):
                rId = blip.get(qn("r:embed"))
                if not rId:
                    continue
                try:
                    ip = d.part.related_parts[rId]
                    idx += 1
                    ext = (ip.content_type.split("/")[-1] or "png").replace("jpeg", "jpg")
                    pp = save_image(ip.blob, assets, stem, idx, ext)
                    alt = _blip_alt(blip, qn) or os.path.splitext(os.path.basename(pp))[0]
                    imgs.append((alt, rel(pp, os.path.dirname(assets))))
                except Exception as e:
                    sys.stderr.write("[warn] docx 图片失败: %s\n" % e)
            comments = []
            if with_comments:
                for cid in ctx["para_comments"]:
                    if cid in comment_map and comment_map[cid] not in comments:
                        comments.append(comment_map[cid])
            items.append({"text": text, "heading": is_heading, "lvl": lvl,
                          "list": list_lvl, "style": style, "imgs": imgs,
                          "comments": comments, "empty": text.strip() == ""})
        elif child.tag == qn("w:tbl"):
            items.append({"table": _render_gfm_table(_docx_table_rows(child, qn))})
    if ctx["revisions"] and not accept_revisions:
        sys.stderr.write(
            "[提示] 检测到修订（tracked changes）：默认按现状保留插入文本、忽略删除文本；"
            "如需接受全部修订请加 --accept-revisions。\n"
        )
    # 重复文本（页眉/页脚）计数，用于去噪
    cnt = Counter(it["text"].strip() for it in items
                  if "text" in it and it["text"].strip())
    out = []
    buf = ""

    def flush():
        nonlocal buf
        if buf.strip():
            out.append(buf.strip())
        buf = ""

    def img_line(label, pp):
        return "![%s](%s)" % (label, pp)

    def emit_comments(it):
        if not it.get("comments"):
            return
        for c in it["comments"]:
            out.append("> 批注：%s" % c)
        out.append("")

    for it in items:
        if "table" in it:
            flush()
            out.extend(it["table"])
            out.append("")
            continue
        text = it["text"].strip()
        imgs = it["imgs"]
        # 跳过页眉/页脚（重复出现）与页码标记
        if text and (cnt[text] >= 10 or PAGE_RE.match(text)):
            for alt, pp in imgs:
                out.append(img_line(alt, pp))
            continue
        if it["empty"]:
            flush()
            for alt, pp in imgs:
                out.append(img_line(alt, pp))
            emit_comments(it)
            continue
        if it["heading"]:
            flush()
            out.append("%s %s" % ("#" * min(max(it["lvl"], 1), 6), text))
            out.append("")
            for alt, pp in imgs:
                out.append(img_line(alt, pp))
            emit_comments(it)
            continue
        if it["list"] is not None:
            flush()
            indent = "  " * it["list"]
            style_l = it["style"].lower()
            numbered = "number" in style_l or "编号" in it["style"]
            marker = "1." if numbered else "-"
            out.append("%s%s %s" % (indent, marker, text))
            out.append("")
            for alt, pp in imgs:
                out.append(img_line(alt, pp))
            emit_comments(it)
            continue
        # 普通段落：句末标点处断段，否则与上行合并为自然段落流
        if buf and buf[-1] in SENT_END:
            flush()
        buf += text
        for alt, pp in imgs:
            buf += "\n\n%s" % img_line(alt, pp)
        if it.get("comments"):
            flush()
            emit_comments(it)
    flush()
    note_lines = []
    for n, kind, nid in ctx["note_refs"]:
        defs = footnote_defs if kind == "footnote" else endnote_defs
        t = defs.get(nid)
        if t:
            note_lines.append("[^%d]: %s" % (n, t))
    if note_lines:
        out.append("")
        out.extend(note_lines)
    return "\n".join(out).strip() + "\n"


def _parse_slide_range(spec, total):
    """解析 --slide-range（如 1-5 或 1,3,5-7），返回 1 起始的页号集合。"""
    if not spec:
        return set(range(1, total + 1))
    chosen = set()
    for part in re.split(r"[,，]", str(spec)):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a.strip()), int(b.strip())
            if start > end:
                raise ValueError("页范围起点大于终点：%s" % part)
            chosen.update(range(start, end + 1))
        else:
            chosen.add(int(part))
    return {n for n in chosen if 1 <= n <= total}


def _pptx_table_rows(table):
    rows = []
    for row in table.rows:
        cells = []
        for c in row.cells:
            cells.append(c.text.replace("\n", " ").strip())
        rows.append(cells)
    return rows


def convert_pptx(src, assets, stem, notes=True, slide_range=None):
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
    prs = Presentation(src)
    idx = 0
    slides = list(prs.slides)
    selected = _parse_slide_range(slide_range, len(slides))
    # 文档标题占 H1：规范要求全文最高标题为唯一的 H1，而逐页小节是 `##`；此前不输出 H1，
    # 导致任何 PPTX 经 convert.py / pipeline.py 都会被门禁 E-STR-01 拦下（2026-12-19 打包验证时实测）。
    # 优先取演示文稿属性里的标题，没有则用文件基名（与 kindle_to_md 输出 `# 书名` 的做法一致）。
    try:
        doc_title = (prs.core_properties.title or "").strip()
    except Exception:
        doc_title = ""
    if doc_title == "PowerPoint Presentation":
        doc_title = ""
    out = ["# " + (doc_title or stem), ""]
    for si, slide in enumerate(slides, 1):
        if si not in selected:
            continue
        out.append("## 第 %d 页" % si)
        out.append("")
        shapes = sorted(slide.shapes, key=lambda s: (s.top or 0, s.left or 0))
        for sh in shapes:
            if getattr(sh, "has_table", False):
                try:
                    if sh.has_table:
                        out.extend(_render_gfm_table(_pptx_table_rows(sh.table)))
                        out.append("")
                        continue
                except Exception as e:
                    sys.stderr.write("[warn] pptx 表格失败: %s\n" % e)
            if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                try:
                    img = sh.image
                    idx += 1
                    p = save_image(img.blob, assets, stem, idx, img.ext or "png")
                    alt = ""
                    try:
                        alt = (sh._element.nvPicPr.cNvPr.get("descr") or "").strip()
                    except Exception:
                        alt = ""
                    label = alt or os.path.splitext(os.path.basename(p))[0]
                    out.append("![%s](%s)" % (label, rel(p, os.path.dirname(assets))))
                except Exception as e:
                    sys.stderr.write("[warn] pptx 图片失败: %s\n" % e)
                    continue
                out.append("")
            elif sh.has_text_frame and sh.text_frame.text.strip():
                # 本模块契约：块（段落/文本框/图片）之间空一行。缺这一行会让相邻文本框在
                # Markdown 里被并成同一个段落（单换行不分段），进而被整理器误判标题。
                # 同一文本框内的各段落同理：text_frame.text 只用单换行连接段落，
                # 整理器会把列表项粘连成一段（如「要点一要点二」），故逐段输出、段间空一行。
                paras = [p.text.strip() for p in sh.text_frame.paragraphs if p.text.strip()]
                is_title = False
                try:
                    is_title = sh.is_placeholder and sh.placeholder_format.type in (
                        PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
                except Exception:
                    is_title = False
                if is_title:
                    out.append("## " + " ".join(paras))
                else:
                    out.append("\n\n".join(paras))
                out.append("")
        # 演讲者备注同样是幻灯片内容的一部分，不抽取就等于静默丢稿。
        # 用引用块与正文区分，避免与幻灯片正文混淆。
        if notes and slide.has_notes_slide:
            notes_text = slide.notes_slide.notes_text_frame.text.strip()
            if notes_text:
                out.append("> **演讲者备注**")
                out.append(">")
                out.append("> 备注：%s" % " ".join(notes_text.split()))
                out.append("")
        out.append("")
    return "\n".join(out).strip() + "\n"


def _load(name):
    """按「长文件名前缀模糊匹配」动态加载同目录脚本（禁止硬编码短名）。"""
    import importlib.util as _ilu
    here = os.path.dirname(os.path.abspath(__file__))
    for f in os.listdir(here):
        if f.endswith(name + ".py") or f.endswith("_" + name + ".py"):
            target = os.path.join(here, f)
            break
    else:
        target = os.path.join(here, name + ".py")
    spec = _ilu.spec_from_file_location(name, target)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fmt", choices=["docx", "pptx"])
    ap.add_argument("src")
    ap.add_argument("-o", "--output", default=None,
                    help="输出 .md（默认与源文件同名的 <基名>.md）")
    ap.add_argument("--no-clean", action="store_true",
                    help="【仅调试】跳过版式自整理；产物为未整理稿，勿直接交付")
    ap.add_argument("--with-comments", action="store_true",
                    help="docx：把批注以引用块附在对应段后")
    ap.add_argument("--accept-revisions", action="store_true",
                    help="docx：接受修订（保留插入文本、丢弃删除文本）")
    ap.add_argument("--no-notes", action="store_true",
                    help="pptx：不抽取演讲者备注")
    ap.add_argument("--slide-range", default=None,
                    help="pptx：仅转换指定页范围，如 1-5 或 1,3,5-7")
    a = ap.parse_args()
    if a.no_clean:
        sys.stderr.write("[警告] --no-clean 仅用于调试：本次产物为**未整理**稿，请勿直接交付。\n")
    stem = os.path.splitext(os.path.basename(a.src))[0]
    out = a.output or (os.path.splitext(a.src)[0] + ".md")
    assets = os.path.join(os.path.dirname(os.path.abspath(out)), "assets_" + stem)
    os.makedirs(assets, exist_ok=True)
    if a.fmt == "docx":
        md = convert_docx(a.src, assets, stem, with_comments=a.with_comments,
                          accept_revisions=a.accept_revisions)
    else:
        try:
            md = convert_pptx(a.src, assets, stem, notes=not a.no_notes,
                              slide_range=a.slide_range)
        except ValueError as e:
            sys.stderr.write("[错误] 页范围参数无效：%s\n" % e)
            return 2
    # 交付产物必须已自整理（convert.py 调用的是上面的转换函数，不会重复整理）。
    if not a.no_clean:
        try:
            md = _load("md_reorganizer").reorganize(md)
        except Exception as e:
            sys.stderr.write("[错误] 版式自整理失败：%s\n" % e)
            sys.stderr.write("[错误] 为遵守「产物必须已自整理」，本次不写盘；请修复后重跑。\n")
            return 1
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    n_img = md.count("![")
    sys.stderr.write("[完成] %s -> %s （图片内联 %d 张，资源 %s）\n" % (a.src, out, n_img, assets))
    return 0


if __name__ == "__main__":
    sys.exit(main())
