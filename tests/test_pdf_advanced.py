# -*- coding: utf-8 -*-
"""PDF 抽取增强：页码范围、扫描阈值、layout 开关、表格与回退、错误处理。"""
import json

import pytest

from conftest import load_script

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None

needs_fitz = pytest.mark.skipif(fitz is None, reason="PyMuPDF 未安装")


# ---------------------------------------------------------------- 纯函数（无 fitz 也可跑）

def test_parse_page_range_forms():
    mod = load_script("extract_text_pdf")
    assert mod.parse_page_range("1-3,7", 10) == [1, 2, 3, 7]
    assert mod.parse_page_range("4", 10) == [4]
    assert mod.parse_page_range("2-", 5) == [2, 3, 4, 5]
    assert mod.parse_page_range("-3", 5) == [1, 2, 3]
    assert mod.parse_page_range("-99", 5) == [1, 2, 3, 4, 5]
    assert mod.parse_page_range("5,1,5,2-3", 10) == [1, 2, 3, 5]
    assert mod.parse_page_range(None, 3) == [1, 2, 3]
    assert mod.parse_page_range("", 3) == [1, 2, 3]


@pytest.mark.parametrize("spec,total", [
    ("0", 5),
    ("6", 5),
    ("1-6", 5),
    ("3-1", 5),
    ("abc", 5),
    ("1-2-3", 5),
    ("-", 5),
    ("1,,x", 5),
    ("-0", 5),
    ("0-3", 5),
])
def test_parse_page_range_rejects_bad_input(spec, total):
    mod = load_script("extract_text_pdf")
    with pytest.raises(mod.PDFError):
        mod.parse_page_range(spec, total)


def test_parse_page_range_rejects_zero_page_pdf():
    mod = load_script("extract_text_pdf")
    with pytest.raises(mod.PDFError):
        mod.parse_page_range(None, 0)


def test_is_scan_page_threshold():
    mod = load_script("extract_text_pdf")
    assert mod.is_scan_page("", 20) is True
    assert mod.is_scan_page("short text", 20) is True
    assert mod.is_scan_page("a" * 19, 20) is True
    assert mod.is_scan_page("a" * 20, 20) is False
    assert mod.is_scan_page("   \n\t  ", 1) is True
    assert mod.is_scan_page("abcde", 5) is False
    assert mod.is_scan_page("abcd", 5) is True
    assert mod.count_text_chars(" a b\n c ") == 3


def test_format_gfm_table_pads_and_escapes():
    mod = load_script("extract_text_pdf")
    md = mod.format_gfm_table([["A|B", "C"], ["1"], [None, "3\n4"]])
    lines = md.splitlines()
    assert lines[0] == "| A\\|B | C |"
    assert lines[1] == "| --- | --- |"
    assert lines[2] == "| 1 |  |"
    assert lines[3] == "|  | 3 4 |"
    assert mod.format_gfm_table([]) == ""
    assert mod.format_gfm_table([[None, ""]]) == ""


# ---------------------------------------------------------------- 合成 PDF 辅助

def _make_pdf(path, pages):
    doc = fitz.open()
    for texts in pages:
        page = doc.new_page()
        for x, y, text in texts:
            page.insert_text(fitz.Point(x, y), text, fontsize=10, fontname="helv")
    doc.save(str(path))
    doc.close()
    return path


def _make_table_pdf(path):
    doc = fitz.open()
    page = doc.new_page()
    xs = [72, 222, 372]
    ys = [100, 130, 160]
    for x in xs:
        page.draw_line(fitz.Point(x, ys[0]), fitz.Point(x, ys[-1]))
    for y in ys:
        page.draw_line(fitz.Point(xs[0], y), fitz.Point(xs[-1], y))
    cells = [("Name", "Value"), ("Alpha", "42")]
    for r, row in enumerate(cells):
        for c, val in enumerate(row):
            page.insert_text(fitz.Point(xs[c] + 8, ys[r] + 19), val,
                             fontsize=10, fontname="helv")
    doc.save(str(path))
    doc.close()
    return path


def _make_zero_page_pdf(path):
    parts = ["%PDF-1.4\n"]
    offsets = []

    def add(s):
        offsets.append(sum(len(x.encode("utf-8")) for x in parts))
        parts.append(s)

    add("1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    add("2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n")
    xref_off = sum(len(x.encode("utf-8")) for x in parts)
    tail = "xref\n0 3\n0000000000 65535 f \n"
    for off in offsets:
        tail += "%010d 00000 n \n" % off
    tail += "trailer\n<< /Size 3 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref_off
    parts.append(tail)
    path.write_bytes("".join(parts).encode("utf-8"))
    return path


# ---------------------------------------------------------------- 扫描件检测

@needs_fitz
def test_scan_page_marked_and_warned(tmp_path, capsys):
    mod = load_script("extract_text_pdf")
    pdf = _make_pdf(tmp_path / "scan_mix.pdf", [
        [(72, 100, "Hi")],
        [(72, 100, "This page has plenty of real text characters here.")],
    ])
    pages = mod.extract_pages(str(pdf), min_chars=20)
    assert pages[0]["is_scan"] is True
    assert pages[1]["is_scan"] is False

    rc = mod.main([str(pdf)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "<!-- 可能为扫描件 -->" in captured.out
    assert "ocr_llm.py" in captured.err and "第 1 页" in captured.err
    assert captured.out.index("This page has plenty") > captured.out.index("可能为扫描件")


@needs_fitz
def test_min_chars_can_be_disabled(tmp_path):
    mod = load_script("extract_text_pdf")
    pdf = _make_pdf(tmp_path / "tiny.pdf", [[(72, 100, "Hi")]])
    pages = mod.extract_pages(str(pdf), min_chars=0)
    assert pages[0]["is_scan"] is False


# ---------------------------------------------------------------- 阅读顺序 / layout

@needs_fitz
def test_layout_two_columns_vs_single_column(tmp_path):
    mod = load_script("extract_text_pdf")
    pdf = _make_pdf(tmp_path / "two_col.pdf", [[
        (50, 100, "LeftA first line"),
        (50, 120, "LeftB second line"),
        (330, 100, "RightA first line"),
        (330, 120, "RightB second line"),
    ]])
    multi = mod.extract_pages(str(pdf), layout=True, tables=False)[0]["text"]
    single = mod.extract_pages(str(pdf), layout=False, tables=False)[0]["text"]
    assert multi.index("LeftB") < multi.index("RightA")
    assert single.index("RightA") < single.index("LeftB")
    assert multi.index("LeftA") < multi.index("RightA")


@needs_fitz
def test_layout_cli_flags(tmp_path, capsys):
    mod = load_script("extract_text_pdf")
    pdf = _make_pdf(tmp_path / "two_col.pdf", [[
        (50, 100, "LeftA first line"),
        (50, 120, "LeftB second line"),
        (330, 100, "RightA first line"),
        (330, 120, "RightB second line"),
    ]])
    assert mod.main([str(pdf), "--single-column"]) == 0
    single = capsys.readouterr().out
    assert single.index("RightA") < single.index("LeftB")
    assert mod.main([str(pdf), "--layout"]) == 0
    multi = capsys.readouterr().out
    assert multi.index("LeftB") < multi.index("RightA")


# ---------------------------------------------------------------- 表格 / 回退

@needs_fitz
def test_tables_gfm_and_no_tables(tmp_path):
    mod = load_script("extract_text_pdf")
    pdf = _make_table_pdf(tmp_path / "table.pdf")
    pages = mod.extract_pages(str(pdf), tables=True, layout=False)
    assert pages[0]["tables"], "find_tables 应识别出带框线的表格"
    table_md = pages[0]["tables"][0]
    assert table_md.startswith("| Name |")
    assert "| --- |" in table_md
    for cell in ("Name", "Value", "Alpha", "42"):
        assert cell in table_md
    assert table_md in pages[0]["text"]
    assert "Alpha" not in pages[0]["text"].replace(table_md, "")

    pages_off = mod.extract_pages(str(pdf), tables=False, layout=False)
    assert pages_off[0]["tables"] == []
    assert "| Name |" not in pages_off[0]["text"]
    assert "Name" in pages_off[0]["text"]


@needs_fitz
def test_tables_fallback_when_find_tables_unavailable(tmp_path, monkeypatch):
    mod = load_script("extract_text_pdf")
    pdf = _make_pdf(tmp_path / "plain_table.pdf", [[
        (50, 100, "Alpha"), (330, 100, "Beta"),
        (50, 130, "Gamma"), (330, 130, "Delta"),
    ]])
    monkeypatch.setattr(mod, "_extract_fitz_page_tables", lambda _page: ([], True))
    pages = mod.extract_pages(str(pdf), tables=True, layout=False)
    assert pages[0]["tables"], "find_tables 不可用时应回退到纯文本表"
    fallback = pages[0]["tables"][0]
    assert fallback.startswith("```text")
    assert "Alpha" in fallback and "Beta" in fallback
    assert "Gamma" in fallback and "Delta" in fallback
    assert fallback in pages[0]["text"]


def test_fallback_table_helper_needs_two_multi_cell_rows():
    mod = load_script("extract_text_pdf")

    class FakePage:
        chars = []

    assert mod._fallback_tables_from_page(FakePage()) == []
    assert mod._extract_fitz_page_tables(None) == ([], True)

    class BrokenPage:
        def find_tables(self):
            raise RuntimeError("boom")

    assert mod._extract_fitz_page_tables(BrokenPage()) == ([], True)


# ---------------------------------------------------------------- 页码范围 / JSON / 输出

@needs_fitz
def test_pages_subset_json_and_output_file(tmp_path, capsys):
    mod = load_script("extract_text_pdf")
    pdf = _make_pdf(tmp_path / "three.pdf", [
        [(72, 100, "Page one has plenty of characters.")],
        [(72, 100, "Page two has plenty of characters.")],
        [(72, 100, "Page three has plenty of characters.")],
    ])
    assert mod.main([str(pdf), "--pages", "3,1", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [p["page"] for p in data["pages"]] == [1, 3]
    for p in data["pages"]:
        assert set(p) == {"page", "text", "tables", "is_scan"}
        assert p["is_scan"] is False
        assert isinstance(p["tables"], list)
    assert "Page one" in data["pages"][0]["text"]
    assert "Page two" not in data["pages"][0]["text"]

    out = tmp_path / "out.md"
    assert mod.main([str(pdf), "--pages", "2", "-o", str(out)]) == 0
    title = capsys.readouterr().out
    assert "已提取" in title
    md = out.read_text(encoding="utf-8")
    assert "<!-- 第 2 页 -->" in md and "Page two" in md
    assert "Page one" not in md and "Page three" not in md


@needs_fitz
def test_pages_out_of_range_clean_error(tmp_path, capsys):
    mod = load_script("extract_text_pdf")
    pdf = _make_pdf(tmp_path / "one.pdf", [[(72, 100, "Only page with enough chars.")]])
    rc = mod.main([str(pdf), "--pages", "1-9"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "越界" in captured.err
    assert "Traceback" not in captured.err
    rc = mod.main([str(pdf), "--pages", "0"])
    captured = capsys.readouterr()
    assert rc == 1 and "Traceback" not in captured.err


# ---------------------------------------------------------------- 错误处理

@needs_fitz
def test_corrupted_empty_and_missing_pdf_clean_error(tmp_path, capsys):
    mod = load_script("extract_text_pdf")
    corrupt = tmp_path / "bad.pdf"
    corrupt.write_bytes(b"not a real pdf at all")
    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    missing = tmp_path / "missing.pdf"

    for path in (corrupt, empty, missing):
        rc = mod.main([str(path)])
        captured = capsys.readouterr()
        assert rc == 1, path
        assert "[错误]" in captured.err
        assert "Traceback" not in captured.err
        with pytest.raises(mod.PDFError):
            mod.extract_pages(str(path))


@needs_fitz
def test_zero_page_pdf_clean_error(tmp_path, capsys):
    mod = load_script("extract_text_pdf")
    pdf = _make_zero_page_pdf(tmp_path / "zero.pdf")
    rc = mod.main([str(pdf)])
    captured = capsys.readouterr()
    assert rc == 1
    assert "零页" in captured.err or "没有页面" in captured.err
    assert "Traceback" not in captured.err


@needs_fitz
def test_encrypted_pdf_clean_error(tmp_path, capsys):
    mod = load_script("extract_text_pdf")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(fitz.Point(72, 100), "Secret text with enough characters.",
                     fontsize=10, fontname="helv")
    pdf = tmp_path / "locked.pdf"
    doc.save(str(pdf), encryption=fitz.PDF_ENCRYPT_AES_256,
             owner_pw="owner-secret", user_pw="user-secret")
    doc.close()

    rc = mod.main([str(pdf)])
    captured = capsys.readouterr()
    assert rc == 1
    assert "加密" in captured.err
    assert "Traceback" not in captured.err


@needs_fitz
def test_help_lists_new_options(tmp_path):
    mod = load_script("extract_text_pdf")
    rc = mod.main(["--help"])
    # argparse --help 走 SystemExit(0)，main 捕获后返回 0
    assert rc == 0


@needs_fitz
def test_extract_text_to_markdown_backward_compatible(tmp_path):
    mod = load_script("extract_text_pdf")
    pdf = _make_pdf(tmp_path / "plain.pdf", [[
        (72, 100, "1 Introduction"),
        (72, 120, "This paragraph verifies that text is extracted intact."),
    ]])
    md = mod.extract_text_to_markdown(str(pdf))
    assert "## 1 Introduction" in md
    assert "This paragraph verifies" in md
    assert "<!-- 第 1 页 -->" in md
