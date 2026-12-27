"""XLSX -> Markdown（xlsx_to_md）：纯标准库解析 OOXML 的端到端与边界用例。

所有样例 xlsx 都用 zipfile 在内存里手写最小 OOXML（workbook / rels / sheet / sharedStrings / styles），
不依赖 openpyxl 或任何外部样本文件。
"""
import json
import zipfile
from xml.sax.saxutils import escape

from conftest import load_script

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _col_letter(idx):
    s = ""
    n = idx + 1
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def _cell_xml(cell):
    """cell: str（共享字符串/内联）或 tuple(tag, value, style) 原生写法。"""
    if isinstance(cell, str):
        return ("<c t='inlineStr'><is><t>%s</t></is></c>" % escape(cell))
    t, v, style = cell
    style_attr = " s='%d'" % style if style is not None else ""
    t_attr = " t='%s'" % t if t is not None else ""
    if t == "inlineStr":
        return "<c%s%s><is><t>%s</t></is></c>" % (style_attr, t_attr, escape(v))
    return "<c%s%s><v>%s</v></c>" % (style_attr, t_attr, escape(str(v)))


def _sheet_xml(rows, merges=None):
    """rows: list[list[cell]]（None 表示该位置不写 c 节点，留空格子占位）。"""
    parts = ["<?xml version='1.0' encoding='UTF-8'?>",
             "<worksheet xmlns='%s'><sheetData>" % NS_MAIN]
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, cell in enumerate(row):
            if cell is None:
                continue
            ref = "%s%d" % (_col_letter(c_idx), r_idx)
            xml = _cell_xml(cell)
            xml = xml.replace("<c", "<c r='%s'" % ref, 1)
            cells.append(xml)
        if cells:
            parts.append("<row r='%d'>%s</row>" % (r_idx, "".join(cells)))
    parts.append("</sheetData>")
    if merges:
        parts.append("<mergeCells count='%d'>" % len(merges))
        for ref in merges:
            parts.append("<mergeCell ref='%s'/>" % ref)
        parts.append("</mergeCells>")
    parts.append("</worksheet>")
    return "".join(parts)


def make_xlsx(path, sheets, shared=None, styles=None, date1904=False):
    """sheets: list of dict(name, rows, merges=None, hidden=False)。"""
    wb = ["<?xml version='1.0' encoding='UTF-8'?>",
          "<workbook xmlns='%s' xmlns:r='%s'>" % (NS_MAIN, NS_REL)]
    if date1904:
        wb.append("<workbookPr date1904='1'/>")
    wb.append("<sheets>")
    rels = ["<?xml version='1.0' encoding='UTF-8'?>",
            "<Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'>"]
    with zipfile.ZipFile(path, "w") as zf:
        for i, sh in enumerate(sheets, start=1):
            state = " state='hidden'" if sh.get("hidden") else ""
            wb.append("<sheet name='%s' sheetId='%d' r:id='rId%d'%s/>"
                      % (escape(sh["name"], {"'": "&apos;"}), i, i, state))
            rels.append(
                "<Relationship Id='rId%d' Type='%s/worksheet' Target='worksheets/sheet%d.xml'/>"
                % (i, NS_REL, i))
            zf.writestr("xl/worksheets/sheet%d.xml" % i,
                        _sheet_xml(sh["rows"], sh.get("merges")))
        wb.append("</sheets></workbook>")
        rels.append("</Relationships>")
        zf.writestr("xl/workbook.xml", "".join(wb))
        zf.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
        if shared is not None:
            items = ["<si><t>%s</t></si>" % escape(s) for s in shared]
            zf.writestr("xl/sharedStrings.xml",
                        "<?xml version='1.0' encoding='UTF-8'?>"
                        "<sst xmlns='%s'>%s</sst>" % (NS_MAIN, "".join(items)))
        if styles is not None:
            zf.writestr("xl/styles.xml", styles)
    return path


def _run(script, argv):
    return script.main(argv)


def test_basic_table_shared_strings_numbers_bool_and_padding(tmp_path, capsys):
    mod = load_script("xlsx_to_md")
    path = make_xlsx(
        tmp_path / "basic.xlsx",
        [{
            "name": "数据",
            "rows": [
                [("s", 0, None), ("s", 1, None), ("s", 2, None)],
                [("s", 3, None), ("n", 42, None), ("b", 1, None)],
                [("inlineStr", "内联|文本", None), ("b", 0, None), None],
            ],
        }],
        shared=["姓名", "数量", "状态", "张三"],
    )
    out = tmp_path / "basic.md"
    assert _run(mod, [str(path), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "## 数据" in md
    assert "| 姓名 | 数量 | 状态 |" in md
    assert "| 张三 | 42 | TRUE |" in md
    # 内联字符串里的竖线被转义；缺失的第三列补空占位
    assert "| 内联\\|文本 | FALSE |  |" in md


def test_multiple_sheets_and_chinese_names(tmp_path, capsys):
    mod = load_script("xlsx_to_md")
    path = make_xlsx(
        tmp_path / "multi.xlsx",
        [
            {"name": "一月", "rows": [["项目", "金额"], ["A", ("n", 10, None)]]},
            {"name": "二月", "rows": [["项目"], ["B"]]},
        ],
    )
    out = tmp_path / "multi.md"
    assert _run(mod, [str(path), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert md.count("## ") == 2
    assert "## 一月" in md and "## 二月" in md
    assert "| 项目 | 金额 |" in md
    assert "| B |" in md


def test_merged_cells_default_blank_and_merge_fill(tmp_path):
    mod = load_script("xlsx_to_md")
    sheets = [{
        "name": "合并",
        "rows": [
            ["标题", None, "C"],
            [None, None, "D"],
        ],
        "merges": ["A1:B2"],
    }]
    path = make_xlsx(tmp_path / "merge.xlsx", sheets)
    out_default = tmp_path / "merge_default.md"
    assert _run(mod, [str(path), "-o", str(out_default)]) == 0
    md = out_default.read_text(encoding="utf-8")
    assert "| 标题 |  | C |" in md
    assert "|  |  | D |" in md

    out_fill = tmp_path / "merge_fill.md"
    assert _run(mod, [str(path), "-o", str(out_fill), "--merge-fill"]) == 0
    md_fill = out_fill.read_text(encoding="utf-8")
    assert "| 标题 | 标题 | C |" in md_fill
    assert "| 标题 | 标题 | D |" in md_fill


def test_dates_builtin_and_custom_format_and_raw_numbers(tmp_path):
    mod = load_script("xlsx_to_md")
    styles = """<?xml version='1.0' encoding='UTF-8'?>
<styleSheet xmlns='%s'>
  <numFmts count='1'>
    <numFmt numFmtId='164' formatCode='yyyy-mm-dd'/>
  </numFmts>
  <cellXfs count='4'>
    <xf numFmtId='0'/>
    <xf numFmtId='14'/>
    <xf numFmtId='164'/>
    <xf numFmtId='2'/>
  </cellXfs>
</styleSheet>""" % NS_MAIN
    path = make_xlsx(
        tmp_path / "dates.xlsx",
        [{
            "name": "日期",
            "rows": [
                ["日期", "自定义", "金额"],
                [("n", 45293, 1), ("n", 45293.5, 2), ("n", 1234.5, 3)],
            ],
        }],
        styles=styles,
    )
    out = tmp_path / "dates.md"
    assert _run(mod, [str(path), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "| 2024-01-02 | 2024-01-02 12:00:00 | 1234.5 |" in md

    out_raw = tmp_path / "dates_raw.md"
    assert _run(mod, [str(path), "-o", str(out_raw), "--raw-numbers"]) == 0
    md_raw = out_raw.read_text(encoding="utf-8")
    assert "| 45293 | 45293.5 | 1234.5 |" in md_raw


def test_formula_takes_cached_value_and_missing_cache_is_blank(tmp_path):
    mod = load_script("xlsx_to_md")
    sheet = ("<?xml version='1.0' encoding='UTF-8'?>"
             "<worksheet xmlns='%s'><sheetData>"
             "<row r='1'><c r='A1' t='inlineStr'><is><t>值</t></is></c></row>"
             "<row r='2'>"
             "<c r='A1'><f>1+1</f><v>2</v></c>"
             "<c r='B1'><f>A1+B1</f></c>"
             "</row>"
             "<row r='3'/>"
             "</sheetData></worksheet>") % NS_MAIN
    path = tmp_path / "formula.xlsx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml",
                    "<?xml version='1.0' encoding='UTF-8'?>"
                    "<workbook xmlns='%s' xmlns:r='%s'><sheets>"
                    "<sheet name='公式' sheetId='1' r:id='rId1'/>"
                    "</sheets></workbook>" % (NS_MAIN, NS_REL))
        zf.writestr("xl/_rels/workbook.xml.rels",
                    "<?xml version='1.0' encoding='UTF-8'?>"
                    "<Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'>"
                    "<Relationship Id='rId1' Type='%s/worksheet' Target='worksheets/sheet1.xml'/>"
                    "</Relationships>" % NS_REL)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)
    out = tmp_path / "formula.md"
    assert _run(mod, [str(path), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "| 值 |  |" in md
    assert "| 2 |  |" in md


def test_empty_rows_skipped_and_single_cell_table(tmp_path):
    mod = load_script("xlsx_to_md")
    sheet = ("<?xml version='1.0' encoding='UTF-8'?>"
             "<worksheet xmlns='%s'><sheetData>"
             "<row r='1'><c r='A1' t='inlineStr'><is><t>唯一</t></is></c></row>"
             "<row r='2'/>"
             "<row r='3'><c r='A3'><v></v></c></row>"
             "</sheetData></worksheet>") % NS_MAIN
    path = tmp_path / "single.xlsx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml",
                    "<?xml version='1.0' encoding='UTF-8'?>"
                    "<workbook xmlns='%s' xmlns:r='%s'><sheets>"
                    "<sheet name='单格' sheetId='1' r:id='rId1'/>"
                    "</sheets></workbook>" % (NS_MAIN, NS_REL))
        zf.writestr("xl/_rels/workbook.xml.rels",
                    "<?xml version='1.0' encoding='UTF-8'?>"
                    "<Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'>"
                    "<Relationship Id='rId1' Type='%s/worksheet' Target='worksheets/sheet1.xml'/>"
                    "</Relationships>" % NS_REL)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)
    out = tmp_path / "single.md"
    assert _run(mod, [str(path), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    lines = [ln for ln in md.splitlines() if ln.strip()]
    assert lines == ["## 单格", "| 唯一 |", "| --- |"]


def test_max_rows_truncates_and_adds_note(tmp_path):
    mod = load_script("xlsx_to_md")
    path = make_xlsx(
        tmp_path / "rows.xlsx",
        [{"name": "长表", "rows": [["头"], ["1"], ["2"], ["3"], ["4"]]}],
    )
    out = tmp_path / "rows.md"
    assert _run(mod, [str(path), "-o", str(out), "--max-rows", "2"]) == 0
    md = out.read_text(encoding="utf-8")
    assert "| 1 |" in md and "| 2 |" in md
    assert "| 3 |" not in md
    assert "已截断" in md and "4 行" in md


def test_sheet_selection_and_missing_sheet(tmp_path, capsys):
    mod = load_script("xlsx_to_md")
    path = make_xlsx(
        tmp_path / "sel.xlsx",
        [
            {"name": "甲", "rows": [["A"], ["1"]]},
            {"name": "乙", "rows": [["B"], ["2"]]},
        ],
    )
    out = tmp_path / "sel.md"
    assert _run(mod, [str(path), "-o", str(out), "--sheet", "乙"]) == 0
    md = out.read_text(encoding="utf-8")
    assert "## 乙" in md and "## 甲" not in md

    assert _run(mod, [str(path), "-o", str(out), "--sheet", "不存在"]) == 1
    assert "未找到工作表" in capsys.readouterr().err


def test_hidden_sheet_skipped_unless_included(tmp_path, capsys):
    mod = load_script("xlsx_to_md")
    path = make_xlsx(
        tmp_path / "hidden.xlsx",
        [
            {"name": "可见", "rows": [["A"]]},
            {"name": "隐藏", "rows": [["B"]], "hidden": True},
        ],
    )
    out = tmp_path / "hidden.md"
    assert _run(mod, [str(path), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "## 可见" in md and "## 隐藏" not in md

    out2 = tmp_path / "hidden_all.md"
    assert _run(mod, [str(path), "-o", str(out2), "--include-hidden"]) == 0
    md2 = out2.read_text(encoding="utf-8")
    assert "## 可见" in md2 and "## 隐藏" in md2


def test_json_output_structure(tmp_path, capsys):
    mod = load_script("xlsx_to_md")
    path = make_xlsx(
        tmp_path / "j.xlsx",
        [{"name": "表", "rows": [["键", "值"], ["a", ("n", 1, None)]]}],
    )
    assert _run(mod, [str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"sheets": [{"name": "表", "rows": [["键", "值"], ["a", "1"]]}]}


def test_corrupted_zip_and_missing_file_give_clean_errors(tmp_path, capsys):
    mod = load_script("xlsx_to_md")
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"not a zip file at all")
    assert _run(mod, [str(bad)]) == 1
    err = capsys.readouterr().err
    assert "不是有效的 xlsx" in err and "Traceback" not in err

    missing = tmp_path / "nope.xlsx"
    assert _run(mod, [str(missing)]) == 1
    assert "找不到文件" in capsys.readouterr().err


def test_empty_workbook_writes_empty_markdown(tmp_path, capsys):
    mod = load_script("xlsx_to_md")
    path = make_xlsx(tmp_path / "empty.xlsx", [])
    out = tmp_path / "empty.md"
    assert _run(mod, [str(path), "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == ""
    assert "没有可导出的工作表" in capsys.readouterr().err


def test_column_alignment_wider_row_expands_table(tmp_path):
    mod = load_script("xlsx_to_md")
    path = make_xlsx(
        tmp_path / "wide.xlsx",
        [{
            "name": "列对齐",
            "rows": [
                ["A", "B"],
                ["1", "2", "3"],
            ],
        }],
    )
    out = tmp_path / "wide.md"
    assert _run(mod, [str(path), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "| A | B |  |" in md
    assert "| --- | --- | --- |" in md
