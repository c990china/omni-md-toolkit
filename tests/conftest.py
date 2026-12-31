"""测试夹具：按脚本自身的加载方式（importlib + 文件路径）加载 scripts/<name>.py，
并在内存里生成 docx / pptx / pdf / epub 样例，不依赖任何外部样本文件。"""
import importlib.util
import sys
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"

# 与 src/omni_md_toolkit/cli.py 的 COMMANDS 保持一致：每个子命令都必须有对应脚本
ALL_SCRIPTS = [
    "ad_clean", "adoc_to_md", "bench_md", "bm25", "bundle_export", "chunk", "cmd_ref", "completion", "config_md", "convert", "corpus_stats", "dedupe", "dir_tree", "doc_contract", "doc_to_docx", "doctor", "docx_merge_table", "docx_pptx_to_md", "eml_to_md", "eval_retrieval", "extract_text_pdf", "feed_gen", "fix_tables", "frontmatter", "fts_index", "html_to_md", "hybrid_search", "ingest", "ipynb_to_md", "jsonl_export", "kindle_to_md", "link_audit", "llm_review", "mcp_server", "md2docx", "md2html", "md_diff", "md_lint", "md_reorganizer", "media_extract", "merge_md", "meta_extract", "name_norm", "normalize", "ocr_llm", "org_to_md", "package_check", "pipeline", "plugins", "redact_md", "release_notes", "report_md", "search_md", "serve_http", "site_map", "snippet_extract", "split_md", "structured_to_md", "subtitle_to_md", "table_extract", "toc_md", "watch_md", "wiki_graph", "xlsx_to_md",
]


def load_script(name):
    """返回全新的模块对象（每个脚本都靠 `__file__` 找同目录的兄弟脚本，故必须按文件路径加载）。"""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(f"omdt_test_{name}", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- 样例文档

DOCX_TITLE = "季度工作报告"
DOCX_PARAS = [
    "本季度共完成十二个交付项目，客户满意度稳步提升。",
    "下季度重点是把自动化流程推广到全部团队。",
]
DOCX_TABLE = [["部门", "完成数", "备注"], ["研发", "7", ""], ["交付", "5", "含两个紧急项目"]]


def make_docx(path, with_table=True):
    from docx import Document

    doc = Document()
    doc.add_heading(DOCX_TITLE, level=1)
    for text in DOCX_PARAS:
        doc.add_paragraph(text)
    if with_table:
        table = doc.add_table(rows=len(DOCX_TABLE), cols=3)
        table.style = "Table Grid"
        for r, row in enumerate(DOCX_TABLE):
            for c, val in enumerate(row):
                table.cell(r, c).text = val
    doc.save(str(path))
    return path


PPTX_SLIDES = [
    ("项目背景", "本项目旨在验证转换链路的稳定性。", "开场先讲背景，控制在两分钟内。"),
    ("主要结论", "三条链路全部通过。", ""),
    ("下一步计划", "下季度推广到全部团队。", "强调时间节点。"),
]


def make_pptx(path):
    from pptx import Presentation

    prs = Presentation()
    for title, body, notes in PPTX_SLIDES:
        slide = prs.slides.add_slide(prs.slide_layouts[1])       # 标题 + 内容
        slide.shapes.title.text = title
        slide.placeholders[1].text_frame.text = body
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
    prs.save(str(path))
    return path


PDF_TITLE = "Conversion Pipelines"
# 非编号标题的判定口径是「加粗且 ≤30 字符」，超过即按正文并段（抽取器的既有启发式）
PDF_PAGES = [
    "This paragraph verifies that body text is extracted intact.\n"
    "1 Introduction\nThis paragraph verifies that text is extracted.\n"
    "1.1 Scope\nThe scope covers two pages.",
    "2 Method\nWe generate the PDF with PyMuPDF and read it back.\n"
    "2.1 Limits\nOnly Latin text is used here.",
]


def make_pdf(path):
    """首页带大字号加粗标题（加粗、≤30 字符、≥24pt 才会被定级为 H1），正文含编号分节标题。"""
    import pymupdf

    doc = pymupdf.open()
    for i, text in enumerate(PDF_PAGES):
        page = doc.new_page()
        top = 72
        if i == 0:
            page.insert_text(pymupdf.Point(72, 100), PDF_TITLE, fontsize=26, fontname="hebo")
            top = 140
        page.insert_textbox(pymupdf.Rect(72, top, 520, 700), text, fontsize=11, fontname="helv")
    doc.save(str(path))
    doc.close()
    return path


# 章节 1 / 章节 2：文件名字典序（a_ < b_）故意与 spine 阅读顺序相反
EPUB_CH1 = ("b_chapter_one.xhtml", "第一章 起点", "这是第一章的正文，讲故事的起点。")
EPUB_CH2 = ("a_chapter_two.xhtml", "第二章 转折", "这是第二章的正文，情节出现转折。")
EPUB_TITLE = "测试之书"


def make_epub(path, title=EPUB_TITLE):
    """最小合法 EPUB：mimetype + container.xml + content.opf（spine：第二章在前）+ 两章 XHTML。

    title=None 生成**没有 <dc:title>** 的书（不少 azw3/mobi 如此），用于覆盖「书名由输出文件名合成」的情形。
    """
    def xhtml(title, body):
        return ('<?xml version="1.0" encoding="utf-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>%s</title></head>'
                '<body><h1>%s</h1><p>%s</p></body></html>' % (title, title, body))

    ch2, ch1 = EPUB_CH2, EPUB_CH1
    opf = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="uid">urn:uuid:12345678-test</dc:identifier>
    %s
    <dc:creator>测试作者</dc:creator>
    <dc:language>zh</dc:language>
  </metadata>
  <manifest>
    <item id="c1" href="%s" media-type="application/xhtml+xml"/>
    <item id="c2" href="%s" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="c2"/><itemref idref="c1"/></spine>
</package>""" % ("<dc:title>%s</dc:title>" % title if title else "", ch1[0], ch2[0])
    container = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/" + ch1[0], xhtml(ch1[1], ch1[2]))
        zf.writestr("OEBPS/" + ch2[0], xhtml(ch2[1], ch2[2]))
    return path


@pytest.fixture
def sample_docx(tmp_path):
    return make_docx(tmp_path / "报告.docx")


@pytest.fixture
def sample_pptx(tmp_path):
    return make_pptx(tmp_path / "幻灯片.pptx")


@pytest.fixture
def sample_pdf(tmp_path):
    return make_pdf(tmp_path / "paper.pdf")


@pytest.fixture
def sample_epub(tmp_path):
    return make_epub(tmp_path / "book.epub")



def pytest_addoption(parser):
    parser.addoption(
        "--update-snapshots",
        action="store_true",
        default=False,
        help="用当前输出重写 tests/snapshots/ 下的 golden 快照",
    )
