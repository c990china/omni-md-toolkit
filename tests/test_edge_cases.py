"""Edge-case tests using tiny synthetic fixtures in tmp_path."""
import datetime
import subprocess
import sys

from conftest import load_script, make_epub

REPO_ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- empty files & unsupported extensions

def test_convert_rejects_zero_byte_txt_file(tmp_path):
    empty = tmp_path / "zero.txt"
    empty.write_bytes(b"")
    out = tmp_path / "out" / "zero.md"
    rc = load_script("convert").run(str(empty), str(out))
    assert rc == 1


def test_convert_rejects_unsupported_extension_uppercase(tmp_path):
    src = tmp_path / "archive.BIN"
    src.write_bytes(b"\x00\x01\x02")
    out = tmp_path / "out" / "archive.md"
    rc = load_script("convert").run(str(src), str(out))
    assert rc == 2


def test_pipeline_empty_folder_exits_zero(tmp_path, monkeypatch, capsys):
    src_dir = tmp_path / "empty_in"
    src_dir.mkdir()
    monkeypatch.setattr(sys, "argv", ["pipeline", str(src_dir)])
    try:
        rc = load_script("pipeline").main()
    except SystemExit as exc:
        rc = exc.code
    assert rc == 0
    assert "未发现支持" in capsys.readouterr().out


# ---------------------------------------------------------------- Chinese filenames & content

def test_convert_chinese_filename_with_spaces_and_content(tmp_path):
    from docx import Document

    src = tmp_path / "2026 年度 总结 报告.docx"
    doc = Document()
    doc.add_heading("年度总结", level=1)
    doc.add_paragraph("本报告包含中文文件名与空格测试。")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "模块"
    tbl.cell(0, 1).text = "状态"
    tbl.cell(1, 0).text = "转换"
    tbl.cell(1, 1).text = "通过"
    doc.save(str(src))

    out = tmp_path / "输出目录" / "2026 年度 总结 报告.md"
    rc = load_script("convert").run(str(src), str(out))
    assert rc == 0 and out.is_file()
    md = out.read_text(encoding="utf-8")
    assert "# 年度总结" in md
    assert "本报告包含中文文件名与空格测试。" in md
    assert "转换" in md and "通过" in md


# ---------------------------------------------------------------- Markdown escaping incl. table pipes

def test_docx_merge_table_escapes_pipe_characters_in_cells(tmp_path):
    from docx import Document

    src = tmp_path / "pipes.docx"
    doc = Document()
    doc.add_heading("Pipe Test", level=1)
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Expression"
    tbl.cell(0, 1).text = "Meaning"
    tbl.cell(1, 0).text = "a | b"
    tbl.cell(1, 1).text = "left|right"
    doc.save(str(src))

    dmt = load_script("docx_merge_table")
    assert dmt.esc("a | b") == r"a \| b"
    md = dmt.convert(str(src), str(tmp_path))
    assert r"a \| b" in md
    assert r"left\|right" in md


def test_docx_merge_table_keeps_normal_data_row_with_number(tmp_path):
    """Regression guard: data row '| 采购 | 1 |' must not be dropped as a shell row."""
    from docx import Document

    src = tmp_path / "shell_guard.docx"
    doc = Document()
    doc.add_heading("清单", level=1)
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "项目"
    tbl.cell(0, 1).text = "数量"
    tbl.cell(1, 0).text = "采购"
    tbl.cell(1, 1).text = "1"
    doc.save(str(src))

    md = load_script("docx_merge_table").convert(str(src), str(tmp_path))
    assert "| 采购 | 1 |" in md


# ---------------------------------------------------------------- Excel empty sheet / blank rows / numeric-date

def test_convert_xlsx_empty_sheet_blank_rows_and_numeric_date_cells(tmp_path):
    from openpyxl import Workbook

    src = tmp_path / "metrics.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Item", "Count", "Date"])
    ws.append([None, None, None])  # blank row
    ws.append(["Alpha", 42, datetime.date(2026, 12, 25)])
    ws.append(["Beta", 3.14, datetime.date(2026, 1, 5)])
    wb.create_sheet("EmptySheet")  # intentionally empty sheet
    wb.save(str(src))

    out = tmp_path / "out" / "metrics.md"
    # Use --no-gate (do_gate=False) because spreadsheets don't emit an H1 heading
    rc = load_script("convert").run(str(src), str(out), do_gate=False)
    assert rc == 0 and out.is_file()
    md = out.read_text(encoding="utf-8")
    assert "Summary" in md
    assert "EmptySheet" in md
    assert "Alpha" in md and "42" in md
    assert "Beta" in md and "3.14" in md
    assert "2026-12-25" in md


# ---------------------------------------------------------------- Word / PowerPoint edge cases

def test_convert_docx_empty_paragraphs_and_bullets(tmp_path):
    from docx import Document

    src = tmp_path / "bullets.docx"
    doc = Document()
    doc.add_paragraph("")  # leading empty paragraph
    doc.add_heading("项目要点", level=1)
    doc.add_paragraph("")  # blank paragraph between heading and bullets
    doc.add_paragraph("第一条要点", style="List Bullet")
    doc.add_paragraph("第二条要点", style="List Bullet")
    doc.add_paragraph("   ")  # whitespace-only paragraph
    doc.save(str(src))

    out = tmp_path / "out" / "bullets.md"
    rc = load_script("convert").run(str(src), str(out))
    assert rc == 0 and out.is_file()
    md = out.read_text(encoding="utf-8")
    assert "# 项目要点" in md
    assert "第一条要点" in md and "第二条要点" in md
    assert "\n\n\n" not in md


def test_convert_pptx_empty_slide_and_bullets(tmp_path):
    from pptx import Presentation

    src = tmp_path / "edge_slides.pptx"
    prs = Presentation()
    # Slide 1: blank layout (no text, no notes)
    prs.slides.add_slide(prs.slide_layouts[6])
    # Slide 2: title + bullet points
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "要点汇总"
    tf = slide.placeholders[1].text_frame
    tf.text = "要点一"
    p = tf.add_paragraph()
    p.text = "要点二"
    p.level = 1
    prs.save(str(src))

    raw = load_script("docx_pptx_to_md").convert_pptx(str(src), str(tmp_path / "assets"), "edge_slides")
    assert "## 第 1 页" in raw and "## 第 2 页" in raw

    out = tmp_path / "out" / "edge_slides.md"
    rc = load_script("convert").run(str(src), str(out))
    assert rc == 0 and out.is_file()
    md = out.read_text(encoding="utf-8")
    assert md.startswith("# edge_slides\n")
    assert "要点汇总" in md and "要点一" in md and "要点二" in md


def test_convert_pptx_separates_bullet_paragraphs(tmp_path):
    """Regression: separate paragraphs inside one PPTX text_frame must not merge (e.g. 要点一要点二)."""
    from pptx import Presentation

    src = tmp_path / "bullets_sep.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "要点汇总"
    tf = slide.placeholders[1].text_frame
    tf.text = "要点一"
    p2 = tf.add_paragraph()
    p2.text = "要点二"
    p2.level = 1
    p3 = tf.add_paragraph()
    p3.text = "要点三"
    p3.level = 1
    prs.save(str(src))

    out = tmp_path / "out" / "bullets_sep.md"
    rc = load_script("convert").run(str(src), str(out))
    assert rc == 0 and out.is_file()
    md = out.read_text(encoding="utf-8")
    assert "要点一要点二" not in md
    assert "要点二要点三" not in md
    lines = [ln.strip() for ln in md.splitlines() if ln.strip()]
    assert "要点一" in lines
    assert "要点二" in lines
    assert "要点三" in lines


# ---------------------------------------------------------------- PDF & EPUB synthetic edge cases

def test_convert_textless_pdf_classified_as_scan_exits_3(tmp_path):
    import pymupdf

    src = tmp_path / "blank.pdf"
    doc = pymupdf.open()
    doc.new_page()  # 0 text chars -> scan route
    doc.save(str(src))
    doc.close()

    conv = load_script("convert")
    assert conv.classify_pdf(str(src)) == "scan"
    out = tmp_path / "out" / "blank.md"
    rc = conv.run(str(src), str(out))
    assert rc == 3
    assert not out.exists()


def test_convert_epub_without_title_uses_output_stem(tmp_path):
    src = make_epub(tmp_path / "无标题书.epub", title=None)
    out = tmp_path / "out" / "无标题书.md"
    rc = load_script("convert").run(str(src), str(out))
    assert rc == 0 and out.is_file()
    md = out.read_text(encoding="utf-8")
    assert md.startswith("# 无标题书\n")


# ---------------------------------------------------------------- CLI missing input / exit codes

def test_docx_merge_table_missing_input_exits_2(tmp_path):
    dmt = load_script("docx_merge_table")
    rc = dmt.main([str(tmp_path / "does_not_exist.docx")])
    assert rc == 2


def test_convert_missing_input_file_exits_nonzero(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "omni_md_toolkit", "convert", str(tmp_path / "missing.docx")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode != 0


# ---------------------------------------------------------------- RAG example smoke test

def test_rag_ingest_demo_produces_md_and_jsonl(tmp_path):
    import json

    script = REPO_ROOT / "examples" / "rag_ingest.py"
    out_dir = tmp_path / "rag_out"
    proc = subprocess.run(
        [sys.executable, str(script), "--demo", "-o", str(out_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    md_files = sorted(p.name for p in out_dir.glob("*.md"))
    assert md_files == ["metrics.md", "overview.md", "中文说明.md"]
    manifest = out_dir / "manifest.jsonl"
    assert manifest.is_file()
    rows = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 3
    for row in rows:
        assert {"source", "output", "title", "char_count", "plain_text_length"} <= row.keys()
        assert row["char_count"] > 0
        assert row["plain_text_length"] > 0
    titles = {row["title"] for row in rows}
    assert "RAG Ingestion Overview" in titles
    assert "中文检索示例" in titles
