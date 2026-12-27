"""本地全文检索 search_md：匹配模式、输出形态、边界与错误处理。"""
import json

import pytest
from conftest import load_script

search_md = load_script("search_md")


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return str(path)


@pytest.fixture
def corpus(tmp_path):
    write(tmp_path / "a.md", "# Alpha\nHello World\nhello again\nfoo-bar baz\n")
    write(tmp_path / "b.md", "nothing here\nHELLO there\n")
    sub = tmp_path / "sub"
    sub.mkdir()
    write(sub / "c.md", "deep Hello line\n")
    return tmp_path


def run(capsys, *argv):
    rc = search_md.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


# ---------------------------------------------------------------- 匹配行号与文本

def test_hit_line_number_and_text(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "hello again")
    assert rc == 0
    assert out.strip() == "%s:3: hello again" % (corpus / "a.md")


def test_nested_dir_requires_recursive(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "deep Hello")
    assert rc == 0 and "未找到" in out
    rc, out, _ = run(capsys, "--dir", corpus, "-r", "deep Hello")
    assert rc == 0
    assert "%s:1: deep Hello line" % (corpus / "sub" / "c.md") in out


# ---------------------------------------------------------------- 匹配模式

def test_case_insensitive_by_default_and_case_flag(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "hello world")
    assert rc == 0
    assert "a.md:2: Hello World" in out
    rc, out, _ = run(capsys, "--dir", corpus, "hello world", "--case")
    assert rc == 0 and "未找到" in out


def test_regex(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "--regex", r"foo-\w+")
    assert rc == 0
    assert "a.md:4: foo-bar baz" in out


def test_invalid_regex_is_clean_error(corpus, capsys):
    rc, out, err = run(capsys, "--dir", corpus, "--regex", "[")
    assert rc == 1
    assert out == "" and "正则表达式无效" in err


def test_word_match(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "hell", "--word")
    assert rc == 0 and "未找到" in out
    rc, out, _ = run(capsys, "--dir", corpus, "hello", "--word")
    assert rc == 0
    assert "a.md:2: Hello World" in out
    assert "a.md:3: hello again" in out


# ---------------------------------------------------------------- 输出形态

def test_json_structure(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "hello again", "--json")
    assert rc == 0
    data = json.loads(out)
    assert len(data) == 1
    item = data[0]
    assert item["file"] == str(corpus / "a.md")
    assert item["line_no"] == 3
    assert item["text"] == "hello again"
    assert item["line"] == "hello again"


def test_count_and_files(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "hello", "--count")
    assert rc == 0 and "命中 3 处，涉及 2 个文件" in out
    rc, out, _ = run(capsys, "--dir", corpus, "hello", "--files")
    assert rc == 0
    lines = out.strip().splitlines()
    assert lines == sorted([str(corpus / "a.md"), str(corpus / "b.md")])


def test_snippet_and_max_results(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "hello", "--snippet", "1")
    assert rc == 0
    assert len(out.strip().splitlines()) == 2          # 每个命中文件仅首条（a/b 两文件）
    rc, out, _ = run(capsys, "--dir", corpus, "hello", "--max-results", "2")
    assert rc == 0
    assert len(out.strip().splitlines()) == 2


# ---------------------------------------------------------------- 边界

def test_no_hits_exits_zero(corpus, capsys):
    rc, out, _ = run(capsys, "--dir", corpus, "zzz-no-such-token")
    assert rc == 0
    assert "未找到" in out


def test_missing_dir_exits_one(capsys, tmp_path):
    rc, out, err = run(capsys, "--dir", tmp_path / "missing", "x")
    assert rc == 1
    assert out == "" and "目录不存在" in err


def test_file_list_input(corpus, capsys):
    rc, out, _ = run(capsys, corpus / "a.md", corpus / "b.md", "hello")
    assert rc == 0
    assert "a.md:2:" in out and "a.md:3:" in out and "b.md:2:" in out


def test_skip_binary_and_oversized_files(tmp_path, capsys):
    (tmp_path / "bin.md").write_bytes(b"hello\x00world\n")
    write(tmp_path / "big.md", "hello " * 100)
    write(tmp_path / "ok.md", "hello\n")
    rc, out, _ = run(capsys, "--dir", tmp_path, "hello", "--max-file", "50")
    assert rc == 0
    assert "ok.md" in out
    assert "bin.md" not in out and "big.md" not in out


def test_invalid_utf8_is_tolerated(tmp_path, capsys):
    (tmp_path / "bad.md").write_bytes(b"hello \xff\xfe world\n")
    rc, out, _ = run(capsys, "--dir", tmp_path, "hello")
    assert rc == 0 and "bad.md:1:" in out
