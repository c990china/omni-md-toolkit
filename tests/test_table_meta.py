"""表格结构化抽取（table_extract）与元数据抽取（meta_extract）。"""
import csv
import json
import sys

from conftest import load_script

SAMPLE_MD = """# 示例文档

前置正文。

| 部门 | 完成数 | 备注 |
| :--- | ---: | :---: |
| 研发 | 7 | 含两个紧急项目 |
| 交付 | 5 | a \\| b 转义管道 |

中间正文。

| 名称 | 值 |
|---|---|
| alpha | 1 |
| beta | 2 |
| gamma | 3 |
"""


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def _run(mod, monkeypatch, capsys, *argv):
    monkeypatch.setattr(sys, "argv", [mod.__name__, *argv])
    rc = mod.main()
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


# ---------------------------------------------------------------- table_extract

def test_parse_single_table_headers_rows_alignment():
    te = load_script("table_extract")
    tables = te.parse_tables(SAMPLE_MD)
    assert len(tables) == 2
    t = tables[0]
    assert t["index"] == 1
    assert t["headers"] == ["部门", "完成数", "备注"]
    assert t["align"] == ["left", "right", "center"]
    assert t["rows"][0] == ["研发", "7", "含两个紧急项目"]


def test_escaped_pipe_stays_in_cell():
    te = load_script("table_extract")
    t = te.parse_tables(SAMPLE_MD)[0]
    assert t["rows"][1][2] == "a | b 转义管道"


def test_fenced_code_table_is_ignored():
    te = load_script("table_extract")
    md = "# x\n\n```md\n| a | b |\n|---|---|\n| 1 | 2 |\n```\n\n| real | ok |\n|---|---|\n| y | n |\n"
    tables = te.parse_tables(md)
    assert len(tables) == 1
    assert tables[0]["headers"] == ["real", "ok"]


def test_malformed_delimiter_not_a_table():
    te = load_script("table_extract")
    md = "| a | b |\n| --- | xx |\n| 1 | 2 |\n"
    assert te.parse_tables(md) == []


def test_multi_tables_json_output(tmp_path, monkeypatch, capsys):
    te = load_script("table_extract")
    md = _write(tmp_path, "a.md", SAMPLE_MD)
    rc, out, err = _run(te, monkeypatch, capsys, str(md), "--json")
    assert rc == 0 and err == ""
    data = json.loads(out)
    assert [t["index"] for t in data] == [1, 2]
    assert data[1]["headers"] == ["名称", "值"]
    assert len(data[1]["rows"]) == 3


def test_index_selects_nth_table(tmp_path, monkeypatch, capsys):
    te = load_script("table_extract")
    md = _write(tmp_path, "a.md", SAMPLE_MD)
    rc, out, _ = _run(te, monkeypatch, capsys, str(md), "--json", "--index", "2")
    assert rc == 0
    data = json.loads(out)
    assert len(data) == 1 and data[0]["headers"] == ["名称", "值"]


def test_index_out_of_range_fails(tmp_path, monkeypatch, capsys):
    te = load_script("table_extract")
    md = _write(tmp_path, "a.md", SAMPLE_MD)
    rc, out, err = _run(te, monkeypatch, capsys, str(md), "--index", "9")
    assert rc == 1
    assert out == "" and "超出范围" in err


def test_min_rows_filters_short_tables(tmp_path, monkeypatch, capsys):
    te = load_script("table_extract")
    md = _write(tmp_path, "a.md", SAMPLE_MD)
    rc, out, _ = _run(te, monkeypatch, capsys, str(md), "--json", "--min-rows", "3")
    assert rc == 0
    data = json.loads(out)
    assert len(data) == 1 and data[0]["headers"] == ["名称", "值"]


def test_csv_single_table_to_file(tmp_path, monkeypatch, capsys):
    te = load_script("table_extract")
    md = _write(tmp_path, "a.md", SAMPLE_MD)
    out_csv = tmp_path / "one.csv"
    rc, out, _ = _run(te, monkeypatch, capsys, str(md), "--csv", "--index", "1",
                      "-o", str(out_csv))
    assert rc == 0 and out == ""
    rows = list(csv.reader(out_csv.read_text(encoding="utf-8").splitlines()))
    assert rows[0] == ["部门", "完成数", "备注"]
    assert rows[2] == ["交付", "5", "a | b 转义管道"]


def test_csv_multi_tables_one_file_per_table(tmp_path, monkeypatch, capsys):
    te = load_script("table_extract")
    md = _write(tmp_path, "a.md", SAMPLE_MD)
    out_dir = tmp_path / "csvs"
    rc, out, _ = _run(te, monkeypatch, capsys, str(md), "--csv", "-o", str(out_dir))
    assert rc == 0 and out == ""
    files = sorted(p.name for p in out_dir.glob("*.csv"))
    assert files == ["table_1.csv", "table_2.csv"]


def test_csv_merge_outputs_all_tables(tmp_path, monkeypatch, capsys):
    te = load_script("table_extract")
    md = _write(tmp_path, "a.md", SAMPLE_MD)
    merged = tmp_path / "all.csv"
    rc, out, _ = _run(te, monkeypatch, capsys, str(md), "--csv", "--merge",
                      "-o", str(merged))
    assert rc == 0 and out == ""
    text = merged.read_text(encoding="utf-8")
    assert "部门,完成数,备注" in text and "名称,值" in text


def test_missing_input_file_fails(tmp_path, monkeypatch, capsys):
    te = load_script("table_extract")
    rc, _, err = _run(te, monkeypatch, capsys, str(tmp_path / "missing.md"), "--json")
    assert rc == 1 and "找不到文件" in err


# ---------------------------------------------------------------- meta_extract

def test_metadata_title_author_date_from_body():
    me = load_script("meta_extract")
    md = (
        "# 季度工作报告\n\n"
        "作者：张三\n"
        "发布日期：2024年3月5日\n\n"
        "研发和交付两个团队完成了季度交付目标。研发团队的交付质量提升。\n"
    )
    meta = me.extract_metadata(md, "report.md")
    assert meta["title"] == "季度工作报告"
    assert meta["author"] == "张三"
    assert meta["date"] == "2024-03-05"
    assert meta["language"] == "zh"
    assert meta["chinese_ratio"] > 0.5
    assert "季度" in meta["keywords"] or "交付" in meta["keywords"]


def test_title_falls_back_to_filename_and_ignores_fenced_h1():
    me = load_script("meta_extract")
    md = "```\n# not a title\n```\n\n正文内容。\n"
    meta = me.extract_metadata(md, "笔记_2023-07-09.md")
    assert meta["title"] == "笔记_2023-07-09"
    assert meta["date"] == "2023-07-09"


def test_english_document_language_and_keywords():
    me = load_script("meta_extract")
    md = (
        "# Pipeline Design\n\n"
        "The pipeline pipeline handles parsing and parsing.\n"
        "A pipeline converts markdown tables reliably.\n"
    )
    meta = me.extract_metadata(md, "design.md")
    assert meta["title"] == "Pipeline Design"
    assert meta["language"] == "en"
    assert meta["chinese_ratio"] == 0.0
    assert "pipeline" in meta["keywords"]


def test_frontmatter_output_and_apply(tmp_path, monkeypatch, capsys):
    me = load_script("meta_extract")
    md = _write(tmp_path, "doc.md", "# 测试标题\n\n这是一段中文正文。\n")
    rc, out, _ = _run(me, monkeypatch, capsys, str(md), "--frontmatter")
    assert rc == 0
    assert out.startswith("---\n")
    assert 'title: "测试标题"' in out
    assert "language: zh" in out
    assert out.rstrip().endswith("---")

    rc, _, _ = _run(me, monkeypatch, capsys, str(md), "--apply")
    assert rc == 0
    written = md.read_text(encoding="utf-8")
    assert written.startswith("---\n")
    assert "# 测试标题" in written
    assert written.count("title:") == 1

    # 再 apply 一次不会重复叠加 frontmatter
    rc, _, _ = _run(me, monkeypatch, capsys, str(md), "--apply")
    assert rc == 0
    again = md.read_text(encoding="utf-8")
    assert again.count("title:") == 1
    assert again.count("\n---\n") == 1


def test_apply_uses_existing_frontmatter_fields(tmp_path, monkeypatch, capsys):
    me = load_script("meta_extract")
    md = _write(tmp_path, "doc.md",
                "---\nauthor: 李四\ndate: 2022-01-02\n---\n\n# 旧文档\n\n正文。\n")
    rc, out, _ = _run(me, monkeypatch, capsys, str(md), "--json")
    assert rc == 0
    data = json.loads(out)
    assert data["title"] == "旧文档"
    assert data["author"] == "李四"
    assert data["date"] == "2022-01-02"


def test_empty_file_metadata(tmp_path, monkeypatch, capsys):
    me = load_script("meta_extract")
    md = _write(tmp_path, "empty.md", "")
    rc, out, _ = _run(me, monkeypatch, capsys, str(md), "--json")
    assert rc == 0
    data = json.loads(out)
    assert data["title"] == "empty"
    assert data["keywords"] == []
    assert data["language"] == "unknown"
    assert data["chinese_ratio"] == 0.0

    rc, fm, _ = _run(me, monkeypatch, capsys, str(md), "--frontmatter")
    assert rc == 0
    assert 'title: "empty"' in fm and "keywords: []" in fm


def test_missing_meta_file_fails(tmp_path, monkeypatch, capsys):
    me = load_script("meta_extract")
    rc, _, err = _run(me, monkeypatch, capsys, str(tmp_path / "nope.md"), "--json")
    assert rc == 1 and "找不到文件" in err
