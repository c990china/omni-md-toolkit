"""代码块抽取 snippet_extract：围栏解析、语言过滤、写文件、语法检查与 JSON 结构。"""
import json

from conftest import load_script

snippet_extract = load_script("snippet_extract")


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return str(path)


def run(capsys, *argv):
    rc = snippet_extract.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


DOC = (
    "# 标题\n"
    "\n"
    "```python title=\"example\"\n"
    "x = 1\n"
    "print(x)\n"
    "```\n"
    "\n"
    "~~~bash\n"
    "echo hi\n"
    "~~~\n"
)

BAD_PY = (
    "intro\n"
    "\n"
    "```python\n"
    "def ok():\n"
    "    return 1\n"
    "```\n"
    "\n"
    "```python\n"
    "a = 1\n"
    "def broken(:\n"
    "    pass\n"
    "```\n"
)


def test_extract_blocks_fields(tmp_path, capsys):
    md = write(tmp_path / "a.md", DOC)
    rc, out, err = run(capsys, md, "--json")
    assert rc == 0 and err == ""
    data = json.loads(out)
    assert [b["lang"] for b in data["blocks"]] == ["python", "bash"]
    assert [b["index"] for b in data["blocks"]] == [1, 2]
    assert [b["line_start"] for b in data["blocks"]] == [3, 8]
    assert [b["line_end"] for b in data["blocks"]] == [6, 10]
    assert data["blocks"][0]["chars"] == len("x = 1\nprint(x)")
    assert data["blocks"][0]["closed"] is True
    assert data["summary"] == {"blocks": 2, "syntax_errors": 0, "unclosed": 0}


def test_lang_filter(tmp_path, capsys):
    md = write(tmp_path / "a.md", DOC)
    rc, out, _ = run(capsys, md, "--lang", "PYTHON", "--json")
    assert rc == 0
    data = json.loads(out)
    assert len(data["blocks"]) == 1 and data["blocks"][0]["lang"] == "python"
    rc, out, _ = run(capsys, md, "--lang", "rust", "--json")
    assert rc == 0 and json.loads(out)["blocks"] == []


def test_out_writes_files_with_extensions(tmp_path, capsys):
    text = DOC + "\n```\nplain\n```\n\n```unknownlang\ny\n```\n"
    md = write(tmp_path / "a.md", text)
    out_dir = tmp_path / "snips"
    rc, out, _ = run(capsys, md, "--out", out_dir, "--json")
    assert rc == 0
    data = json.loads(out)
    names = sorted(p.name for p in out_dir.iterdir())
    assert names == ["001.py", "002.sh", "003.txt", "004.txt"]
    assert (out_dir / "001.py").read_text(encoding="utf-8") == "x = 1\nprint(x)"
    assert (out_dir / "002.sh").read_text(encoding="utf-8") == "echo hi"
    assert all("file" in b for b in data["blocks"])


def test_check_syntax_good_and_bad_with_line_mapping(tmp_path, capsys):
    md = write(tmp_path / "a.md", BAD_PY)
    rc, out, _ = run(capsys, md, "--check-syntax", "--json")
    assert rc == 0
    data = json.loads(out)
    assert len(data["errors"]) == 1
    err = data["errors"][0]
    assert err["index"] == 2
    assert err["content_line"] == 2
    assert err["line"] == 10          # 第 9 行开围栏，块内第 2 行 → 原文件第 10 行
    assert data["summary"]["syntax_errors"] == 1

    rc, out, _ = run(capsys, md, "--check-syntax", "--strict")
    assert rc == 1
    assert "L10" in out


def test_check_syntax_only_flags_python(tmp_path, capsys):
    md = write(tmp_path / "a.md", "```bash\nif [ -f x ]; then\n```\n")
    rc, out, _ = run(capsys, md, "--check-syntax", "--strict", "--json")
    assert rc == 0 and json.loads(out)["errors"] == []


def test_unclosed_fence_runs_to_eof(tmp_path, capsys):
    md = write(tmp_path / "a.md", "text\n```python\nx = 1\nprint(x)\n")
    rc, out, err = run(capsys, md, "--json")
    assert rc == 0
    data = json.loads(out)
    b = data["blocks"][0]
    assert b["closed"] is False
    assert b["line_start"] == 2 and b["line_end"] == 4
    assert data["unclosed"] == [1] and err == ""
    rc, out, err = run(capsys, md, "--strict")
    assert rc == 1 and "未闭合" in err


def test_nested_and_indented_and_empty(tmp_path, capsys):
    text = (
        "    ```python\n"
        "    indented = True\n"
        "    ```\n"
        "\n"
        "````markdown\n"
        "```python\n"
        "inner = 1\n"
        "```\n"
        "````\n"
        "\n"
        "```\n"
        "```\n"
    )
    md = write(tmp_path / "a.md", text)
    rc, out, _ = run(capsys, md, "--json")
    assert rc == 0
    data = json.loads(out)
    assert len(data["blocks"]) == 2
    outer = data["blocks"][0]
    assert outer["lang"] == "markdown" and outer["line_start"] == 5 and outer["line_end"] == 9
    assert "```python" in snippet_extract.extract_blocks(text)[0]["content"]
    empty = data["blocks"][1]
    assert empty["lang"] == "" and empty["chars"] == 0


def test_no_blocks(tmp_path, capsys):
    md = write(tmp_path / "a.md", "# 只有正文\n\n没有代码块。\n")
    rc, out, err = run(capsys, md)
    assert rc == 0 and "未发现代码块" in out and err == ""
    rc, out, _ = run(capsys, md, "--json")
    assert json.loads(out)["blocks"] == []


def test_human_output_and_missing_file(tmp_path, capsys):
    md = write(tmp_path / "a.md", DOC)
    rc, out, _ = run(capsys, md)
    assert rc == 0
    assert "#1 python L3-L6" in out and "#2 bash L8-L10" in out
    rc, out, err = run(capsys, tmp_path / "missing.md")
    assert rc == 1 and "文件不存在" in err and out == ""
