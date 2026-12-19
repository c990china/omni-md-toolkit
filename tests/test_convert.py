"""convert：单文件统一入口。docx / pptx / pdf / epub → 同名 .md，且过质量门禁。"""
from pathlib import Path

from conftest import (
    DOCX_PARAS, DOCX_TITLE, EPUB_CH1, EPUB_CH2, EPUB_TITLE, PDF_TITLE, PPTX_SLIDES,
    load_script, make_pptx,
)


def _run(tmp_path, src, *extra):
    """把 src 转到独立的 out/ 目录，返回 (退出码, out 目录)。"""
    out_dir = tmp_path / "out"
    src = Path(src)
    rc = load_script("convert").run(str(src), str(out_dir / (src.stem + ".md")), *extra)
    return rc, out_dir


# ---------------------------------------------------------------- docx

def test_convert_docx_end_to_end(tmp_path, sample_docx):
    rc, out_dir = _run(tmp_path, sample_docx)
    md_path = out_dir / "报告.md"
    assert rc == 0 and md_path.is_file()
    md = md_path.read_text(encoding="utf-8")
    assert f"# {DOCX_TITLE}" in md                       # Heading 1 → 一级标题
    for para in DOCX_PARAS:
        assert para in md                                # 正文逐字保留
    assert "研发" in md and "含两个紧急项目" in md
    assert md.count("|") >= 8                            # 表格仍是 Markdown 表格


def test_convert_docx_extracts_images_next_to_output(tmp_path):
    from docx import Document
    from docx.shared import Inches
    from PIL import Image

    png = tmp_path / "dot.png"
    Image.new("RGB", (16, 16), "red").save(png)
    docx_path = tmp_path / "带图.docx"
    doc = Document()
    doc.add_heading("带图文档", level=1)
    doc.add_paragraph("下面有一张图。")
    doc.add_picture(str(png), width=Inches(0.3))
    doc.save(str(docx_path))

    rc, out_dir = _run(tmp_path, docx_path)
    md = (out_dir / "带图.md").read_text(encoding="utf-8")
    images = [p for p in (out_dir / "assets_带图").iterdir() if p.is_file()]
    assert rc == 0
    assert len(images) == 1                              # 图片落盘到 assets_<基名>/
    assert md.count("![") == 1 and images[0].name in md  # 且以相对路径引用


# ---------------------------------------------------------------- pptx

def test_convert_pptx_keeps_speaker_notes(tmp_path, sample_pptx):
    rc, out_dir = _run(tmp_path, sample_pptx)
    md = (out_dir / "幻灯片.md").read_text(encoding="utf-8")
    assert rc == 0
    assert md.startswith("# 幻灯片\n")                      # 文档标题占 H1（属性无标题时用文件基名）
    for title, body, notes in PPTX_SLIDES:
        assert title in md and body in md
        if notes:
            assert notes in md                            # 备注即内容，缺备注＝丢稿
    assert md.count("演讲者备注") == 2


def test_convert_pptx_uses_document_property_title_as_h1(tmp_path):
    from pptx import Presentation

    deck = make_pptx(tmp_path / "deck.pptx")
    prs = Presentation(str(deck))
    prs.core_properties.title = "第三季度汇报"
    prs.save(str(deck))
    rc, out_dir = _run(tmp_path, deck)
    assert rc == 0                                       # 有唯一 H1 才能过门禁 E-STR-01
    assert (out_dir / "deck.md").read_text(encoding="utf-8").startswith("# 第三季度汇报\n")


# ---------------------------------------------------------------- pdf（文本型）

def test_convert_pdf_end_to_end(tmp_path, sample_pdf):
    rc, out_dir = _run(tmp_path, sample_pdf)
    md = (out_dir / "paper.md").read_text(encoding="utf-8")
    assert rc == 0
    for fragment in (PDF_TITLE, "Introduction", "Scope", "Method", "read it back", "Limits"):
        assert fragment in md, fragment
    assert md.lstrip().startswith("<!-- 第 1 页 -->\n\n# " + PDF_TITLE)       # 大字号标题 → H1


# ---------------------------------------------------------------- epub / Kindle

def test_convert_epub_follows_spine_order(tmp_path, sample_epub):
    rc, out_dir = _run(tmp_path, sample_epub)
    md = (out_dir / "book.md").read_text(encoding="utf-8")
    assert rc == 0 and EPUB_TITLE in md
    # 样例的文件名字典序（a_chapter_two < b_chapter_one）与 spine 相反：阅读顺序必须以 spine 为准
    assert md.index(EPUB_CH2[1]) < md.index(EPUB_CH1[1])
    assert md.index(EPUB_CH2[2]) < md.index(EPUB_CH1[2])
    assert "测试作者" in md                                # 元数据保留


def test_parse_opf_keeps_spine_order_instead_of_sorting():
    k = load_script("kindle_to_md")
    opf = ('<manifest>'
           '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
           '<item id="b" href="b.xhtml" media-type="application/xhtml+xml"/>'
           '<item id="c" href="c.xhtml" media-type="application/xhtml+xml"/>'
           '</manifest><spine><itemref idref="c"/><itemref idref="a"/><itemref idref="b"/></spine>')
    _, spine, _ = k._parse_opf(opf)
    assert spine == [2, 0, 1]                             # 阅读顺序以 spine 为准，绝不 sorted()


# ---------------------------------------------------------------- 路由与失败路径

def test_convert_rejects_unsupported_extension(tmp_path):
    (tmp_path / "x.xyz").write_text("x", encoding="utf-8")
    rc, _ = _run(tmp_path, tmp_path / "x.xyz")
    assert rc == 2


def test_convert_image_is_handed_to_the_vision_model(tmp_path, capsys):
    """扫描件 / 图片：不做 OCR，渲染页面后以退出码 3 交作业单，且不产出半成品。"""
    from PIL import Image

    img = tmp_path / "scan.png"
    Image.new("RGB", (40, 40), "white").save(img)
    rc, out_dir = _run(tmp_path, img)
    assert rc == 3                                       # 3 = 待当前模型接手，不是失败
    assert not (out_dir / "scan.md").exists()
    pages = list((tmp_path / "_pages" / "scan").iterdir())
    assert [p.name for p in pages if p.suffix == ".png"] == ["page_01.png"]
    err = capsys.readouterr().err
    assert "视觉识别" in err and "page_01_ocr.md" in err   # 作业单写明读哪张图、写到哪个稿
    assert err.count("切换到具备视觉能力的模型后重跑") == 1   # 同一句提醒不重复打印


def test_convert_refuses_to_deliver_empty_output(tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("   \n\n", encoding="utf-8")
    rc, _ = _run(tmp_path, empty)
    assert rc == 1                                       # 空产物不视为成功


def test_convert_delivers_only_one_file(tmp_path, sample_docx):
    rc, out_dir = _run(tmp_path, sample_docx)
    assert rc == 0
    assert [p.name for p in out_dir.glob("*.md")] == ["报告.md"]     # 不产 _整理.md 之类的副本
