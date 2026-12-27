"""csv_to_md 测试：分隔符嗅探、转义、引号/换行字段、BOM/GBK、no-header、max-rows、空/异常输入。"""
import io
import json
import sys

from conftest import load_script


def run_main(argv):
    mod = load_script("csv_to_md")
    return mod.main(list(argv))


def run_stdin(monkeypatch, data, argv):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8"))
    return run_main(argv)


def convert_file(tmp_path, content, suffix=".csv", encoding="utf-8", extra=()):
    src = tmp_path / ("in" + suffix)
    src.write_bytes(content.encode(encoding) if isinstance(content, str) else content)
    out = tmp_path / "out.md"
    rc = run_main([str(src), "-o", str(out), *extra])
    return rc, out


def test_delimiter_sniffing_csv_tsv_semicolon(tmp_path):
    text = "名称;数量;备注\n苹果;3;红色\n香蕉;5;黄色\n"
    rc, out = convert_file(tmp_path, text, extra=["--delimiter", "auto"])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "| 名称 | 数量 | 备注 |" in md
    assert "| 苹果 | 3 | 红色 |" in md

    tsv = tmp_path / "data.tsv"
    tsv.write_text("a\tb\n1\t2\n", encoding="utf-8")
    out_tsv = tmp_path / "data.md"
    assert run_main([str(tsv), "-o", str(out_tsv)]) == 0
    assert "| a | b |" in out_tsv.read_text(encoding="utf-8")

    # Sniffer 失败（单列）回退逗号，仍能正常出表
    single = tmp_path / "single.csv"
    single.write_text("only\nvalue\n", encoding="utf-8")
    out_single = tmp_path / "single.md"
    assert run_main([str(single), "-o", str(out_single)]) == 0
    assert "| only |" in out_single.read_text(encoding="utf-8")


def test_escape_pipe_newline_and_whitespace(tmp_path):
    content = 'plain,has|pipe,"multi\nline",  padded  \nok,end,1,2\n'
    rc, out = convert_file(tmp_path, content, extra=["--delimiter", ","])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "has\\|pipe" in md
    assert "multi<br>line" in md
    assert "&nbsp;padded&nbsp;" in md
    # 每行恰好 4 列（转义不破坏列数）
    data_rows = [ln for ln in md.splitlines() if ln.startswith("|") and "---" not in ln]
    assert len(data_rows) == 2
    assert data_rows[0].count(" | ") == 3
    assert data_rows[1].count(" | ") == 3


def test_quoted_commas_and_multiline_fields(tmp_path):
    content = 'id,desc\n1,"hello, world"\n2,"line1\nline2"\n'
    rc, out = convert_file(tmp_path, content)
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    # 引号内的逗号不分列
    assert "| 1 | hello, world |" in md
    assert "| 2 | line1<br>line2 |" in md


def test_utf8_bom_and_gbk(tmp_path):
    bom = "列A,列B\n甲,乙\n"
    rc, out = convert_file(tmp_path, bom, encoding="utf-8-sig")
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert md.startswith("| 列A | 列B |")
    assert "\ufeff" not in md

    gbk_dir = tmp_path / "gbk"
    gbk_dir.mkdir()
    rc, out = convert_file(gbk_dir, "姓名,城市\n张三,北京\n", encoding="gbk")
    assert rc == 0
    assert "| 张三 | 北京 |" in out.read_text(encoding="utf-8")


def test_no_header_generates_column_names(tmp_path):
    rc, out = convert_file(tmp_path, "1,2,3\na,b\n", extra=["--no-header"])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "| 列1 | 列2 | 列3 |" in md
    # 短行补空
    assert "| a | b |  |" in md


def test_ragged_rows_padded(tmp_path):
    rc, out = convert_file(tmp_path, "a,b,c\n1\n2,3\n")
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "| 1 |  |  |" in md
    assert "| 2 | 3 |  |" in md


def test_max_rows_truncates_with_note(tmp_path):
    content = "h\n1\n2\n3\n4\n"
    rc, out = convert_file(tmp_path, content, extra=["--max-rows", "2"])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "| 1 |" in md and "| 2 |" in md
    assert "| 3 |" not in md
    assert "共 4 行" in md and "前 2 行" in md


def test_json_output(tmp_path, capsys):
    src = tmp_path / "in.csv"
    src.write_text("h1,h2\na,b\nc,d\n", encoding="utf-8")
    rc = run_main([str(src), "--json", "--max-rows", "1"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {"header": ["h1", "h2"], "rows": [["a", "b"]], "total_rows": 2}


def test_only_header_outputs_empty_table(tmp_path):
    rc, out = convert_file(tmp_path, "a,b\n")
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "| a | b |" in md and "| --- | --- |" in md
    assert len(md.strip().splitlines()) == 2


def test_empty_file_clean(tmp_path):
    rc, out = convert_file(tmp_path, "")
    assert rc == 0
    assert out.read_text(encoding="utf-8") == ""


def test_binary_garbage_reports_clean_error(tmp_path, capsys):
    rc, out = convert_file(tmp_path, b"\x00\x01\x02\xff\xfe")
    assert rc == 1
    err = capsys.readouterr().err
    assert "二进制" in err
    assert "Traceback" not in err


def test_undecodable_text_reports_clean_error(tmp_path, capsys):
    # 既非合法 utf-8 也非合法 gbk 的字节序列
    rc, out = convert_file(tmp_path, b"\xff\xfe\x80\x80\x81\x81")
    assert rc == 1
    assert "无法解码" in capsys.readouterr().err


def test_stdin_stdout_and_explicit_delimiter(monkeypatch, capsys):
    rc = run_stdin(monkeypatch, b"a;b\n1;2\n", ["-", "--delimiter", ";"])
    assert rc == 0
    assert "| a | b |" in capsys.readouterr().out


def test_missing_file_and_negative_max_rows(tmp_path, capsys):
    assert run_main([str(tmp_path / "nope.csv")]) == 1
    assert "文件不存在" in capsys.readouterr().err

    src = tmp_path / "x.csv"
    src.write_text("a\n1\n", encoding="utf-8")
    assert run_main([str(src), "--max-rows", "-1"]) == 1
    assert "不能为负数" in capsys.readouterr().err
