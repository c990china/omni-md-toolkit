# -*- coding: utf-8 -*-
"""md2docx：Markdown -> DOCX 的结构、样式、图片与 CLI 边界测试。"""
from pathlib import Path

from PIL import Image

from conftest import load_script

mod = load_script("md2docx")


def _make_image(path, size=(400, 200)):
    Image.new("RGB", size, (30, 120, 200)).save(str(path))
    return path


def test_build_document_structure_styles_and_image(tmp_path):
    from docx import Document

    img = _make_image(tmp_path / "pic.png")
    md = (
        "# 主标题\n\n"
        "普通段落含 **粗体**、*斜体* 和 `inline_code`。\n\n"
        "## 二级标题\n\n"
        "- 无序一\n  - 嵌套项\n- 无序二\n\n"
        "1. 有序一\n2. 有序二\n\n"
        "| 列A | 列B |\n| --- | --- |\n| a1 | b1 |\n| a2 | b2 |\n\n"
        "```python\nprint(1)\nprint(2)\n```\n\n"
        "> 引用一句\n\n"
        "![示意图](pic.png)\n"
    )
    doc = mod.build_document(md, base_dir=str(tmp_path))
    out = tmp_path / "out.docx"
    doc.save(str(out))

    loaded = Document(str(out))
    by_text = {}
    for p in loaded.paragraphs:
        if p.text.strip():
            by_text.setdefault(p.text.strip(), p)

    assert loaded.paragraphs[0].style.name == "Heading 1"
    assert loaded.paragraphs[0].text == "主标题"
    assert by_text["二级标题"].style.name == "Heading 2"

    body = by_text["普通段落含 粗体、斜体 和 inline_code。"]
    runs = {r.text: r for r in body.runs}
    assert runs["粗体"].bold is True
    assert runs["斜体"].italic is True
    assert runs["inline_code"].font.name == "Consolas"

    assert by_text["无序一"].style.name == "List Bullet"
    assert by_text["嵌套项"].style.name.startswith("List Bullet")
    assert by_text["有序一"].style.name == "List Number"

    code_paras = [p for p in loaded.paragraphs if "print(1)" in p.text]
    assert len(code_paras) == 1 and "print(2)" in code_paras[0].text
    assert all(r.font.name == "Consolas" for r in code_paras[0].runs)
    quote = by_text["引用一句"]
    assert quote.paragraph_format.left_indent is not None
    quote_xml = quote._p.xml
    assert "w:shd" in quote_xml

    assert len(loaded.tables) == 1
    table = loaded.tables[0]
    assert len(table.rows) == 3 and len(table.columns) == 2
    assert table.cell(0, 0).text == "列A" and table.cell(0, 1).text == "列B"
    assert table.cell(2, 1).text == "b2"

    assert len(loaded.inline_shapes) == 1
    shape = loaded.inline_shapes[0]
    section = loaded.sections[-1]
    max_width = section.page_width - section.left_margin - section.right_margin
    assert shape.width <= max_width
    assert img.is_file()


def test_default_font_and_custom_font(tmp_path):
    from docx import Document

    md_file = tmp_path / "a.md"
    md_file.write_text("# 标题\n\n正文\n", encoding="utf-8")

    out_default = mod.convert_file(str(md_file))
    assert Path(out_default).name == "a.docx"
    doc = Document(out_default)
    assert doc.styles["Normal"].font.name == "宋体"
    assert doc.styles["Heading 1"].font.name == "黑体"

    out_custom = mod.convert_file(
        str(md_file), output_path=str(tmp_path / "b.docx"), font="微软雅黑")
    doc2 = Document(out_custom)
    assert doc2.styles["Normal"].font.name == "微软雅黑"


def test_missing_image_does_not_crash(tmp_path):
    md = "![缺失](no_such.png)\n\n正文\n"
    doc = mod.build_document(md, base_dir=str(tmp_path))
    texts = [p.text for p in doc.paragraphs]
    assert any("图片缺失" in t for t in texts)
    assert len(doc.inline_shapes) == 0


def test_error_cases_exit_1_cleanly(tmp_path, capsys):
    assert mod.main([str(tmp_path / "missing.md")]) == 1
    assert "不存在" in capsys.readouterr().err

    empty = tmp_path / "empty.md"
    empty.write_text("\n  \n", encoding="utf-8")
    assert mod.main([str(empty)]) == 1
    assert "空文件" in capsys.readouterr().err

    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00invalid")
    assert mod.main([str(bad)]) == 1
    err = capsys.readouterr().err
    assert "UTF-8" in err and "Traceback" not in err


def test_main_success_and_custom_output(tmp_path, capsys):
    md = tmp_path / "doc.md"
    md.write_text("## 小节\n\n正文\n", encoding="utf-8")
    out = tmp_path / "custom.docx"
    rc = mod.main([str(md), "-o", str(out), "--font", "黑体"])
    assert rc == 0 and out.is_file()
    assert "已生成 DOCX" in capsys.readouterr().err

    from docx import Document
    doc = Document(str(out))
    assert any(p.style.name == "Heading 2" and p.text == "小节" for p in doc.paragraphs)
