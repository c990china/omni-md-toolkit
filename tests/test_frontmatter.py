"""YAML frontmatter：get / set / delete / check、类型、往返与边界（CRLF/BOM/非开头）。"""
import json
from pathlib import Path

import pytest
from conftest import load_script

frontmatter = load_script("frontmatter")


def write(path, text, encoding="utf-8"):
    path.write_text(text, encoding=encoding)
    return str(path)


def run(capsys, *argv):
    rc = frontmatter.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def get_json(capsys, path, key=None):
    argv = ["get", path]
    if key is not None:
        argv.append(key)
    argv.append("--json")
    rc, out, err = run(capsys, *argv)
    assert rc == 0, err
    return json.loads(out)


@pytest.fixture
def sample(tmp_path):
    text = (
        "---\n"
        "title: Hello World\n"
        "author:\n"
        "  name: Alice\n"
        "  age: 30\n"
        "tags:\n"
        "  - alpha\n"
        "  - 'beta gamma'\n"
        "keywords: [one, two]\n"
        "draft: false\n"
        "version: 1.5\n"
        "---\n"
        "# Heading\n\nBody text.\n"
    )
    return Path(write(tmp_path / "doc.md", text))


# ---------------------------------------------------------------- get

def test_get_whole_plain_and_json(sample, capsys):
    rc, out, _ = run(capsys, "get", sample)
    assert rc == 0
    assert "title: Hello World" in out
    assert "author:\n  name: Alice" in out
    assert "draft: false" in out

    data = get_json(capsys, sample)
    assert data == {
        "title": "Hello World",
        "author": {"name": "Alice", "age": 30},
        "tags": ["alpha", "beta gamma"],
        "keywords": ["one", "two"],
        "draft": False,
        "version": 1.5,
    }


def test_get_scalar_and_structured_keys(sample, capsys):
    rc, out, _ = run(capsys, "get", sample, "title")
    assert rc == 0 and out.strip() == "Hello World"
    rc, out, _ = run(capsys, "get", sample, "draft")
    assert rc == 0 and out.strip() == "false"
    rc, out, _ = run(capsys, "get", sample, "version")
    assert rc == 0 and out.strip() == "1.5"
    assert get_json(capsys, sample, "tags") == ["alpha", "beta gamma"]
    assert get_json(capsys, sample, "keywords") == ["one", "two"]
    assert get_json(capsys, sample, "author") == {"name": "Alice", "age": 30}


def test_get_nested_mapping_plain(sample, capsys):
    rc, out, _ = run(capsys, "get", sample, "author")
    assert rc == 0
    assert "name: Alice" in out and "age: 30" in out


def test_get_missing_key_exits_1(sample, capsys):
    rc, out, err = run(capsys, "get", sample, "nope")
    assert rc == 1
    assert "键不存在" in err and out == ""


def test_get_no_frontmatter_and_empty_file(tmp_path, capsys):
    plain = Path(write(tmp_path / "plain.md", "# Just a heading\n"))
    rc, out, _ = run(capsys, "get", plain)
    assert rc == 0 and out == ""
    assert get_json(capsys, plain) == {}
    rc, _, err = run(capsys, "get", plain, "title")
    assert rc == 1 and "键不存在" in err

    empty = tmp_path / "empty.md"
    empty.write_text("", encoding="utf-8")
    assert get_json(capsys, empty) == {}


# ---------------------------------------------------------------- set / delete

def test_set_creates_frontmatter_on_plain_file(tmp_path, capsys):
    doc = Path(write(tmp_path / "plain.md", "# Title\n\nBody\n"))
    rc, _, err = run(capsys, "set", doc, "title", "Hello")
    assert rc == 0, err
    text = doc.read_text(encoding="utf-8")
    assert text == "---\ntitle: Hello\n---\n# Title\n\nBody\n"
    assert frontmatter.parse_lines(frontmatter.split_frontmatter(text)["lines"])["data"] == {
        "title": "Hello"
    }


def test_set_creates_frontmatter_on_empty_file(tmp_path, capsys):
    doc = tmp_path / "empty.md"
    doc.write_text("", encoding="utf-8")
    rc, _, _ = run(capsys, "set", doc, "title", "New")
    assert rc == 0
    assert doc.read_text(encoding="utf-8") == "---\ntitle: New\n---\n"
    assert get_json(capsys, doc, "title") == "New"


def test_set_updates_and_preserves_body_and_other_keys(sample, capsys):
    rc, _, err = run(capsys, "set", sample, "title", "Updated")
    assert rc == 0, err
    text = sample.read_text(encoding="utf-8")
    assert text.endswith("# Heading\n\nBody text.\n")
    data = get_json(capsys, sample)
    assert data["title"] == "Updated"
    assert data["author"] == {"name": "Alice", "age": 30}
    assert data["tags"] == ["alpha", "beta gamma"]


def test_set_auto_types_numbers_and_bools(tmp_path, capsys):
    doc = Path(write(tmp_path / "t.md", "body\n"))
    for key, value, expected in [
        ("count", "42", 42),
        ("neg", "-7", -7),
        ("ratio", "3.14", 3.14),
        ("flag", "true", True),
        ("off", "False", False),
    ]:
        rc, _, err = run(capsys, "set", doc, key, value)
        assert rc == 0, err
        assert get_json(capsys, doc, key) == expected
    rc, out, _ = run(capsys, "check", doc, "--strict")
    assert rc == 0 and "正确" in out


def test_set_raw_forces_string(tmp_path, capsys):
    doc = Path(write(tmp_path / "t.md", "body\n"))
    rc, _, _ = run(capsys, "set", doc, "code", "007", "--raw")
    assert rc == 0
    assert get_json(capsys, doc, "code") == "007"
    rc, _, _ = run(capsys, "set", doc, "flag", "true", "--raw")
    assert rc == 0
    assert get_json(capsys, doc, "flag") == "true"
    rc, _, _ = run(capsys, "set", doc, "lst", "[a, b]", "--raw")
    assert rc == 0
    assert get_json(capsys, doc, "lst") == "[a, b]"
    assert '"007"' in doc.read_text(encoding="utf-8")


def test_set_inline_list_value(tmp_path, capsys):
    doc = Path(write(tmp_path / "t.md", "body\n"))
    rc, _, _ = run(capsys, "set", doc, "tags", "[a, b]")
    assert rc == 0
    assert get_json(capsys, doc, "tags") == ["a", "b"]
    rc, out, _ = run(capsys, "get", doc, "tags")
    assert rc == 0 and out.strip() == "[a, b]"


def test_set_delete_without_value(sample, capsys):
    rc, _, err = run(capsys, "set", sample, "draft", "--delete")
    assert rc == 0, err
    rc, _, err = run(capsys, "get", sample, "draft")
    assert rc == 1 and "键不存在" in err
    data = get_json(capsys, sample)
    assert "draft" not in data
    assert data["title"] == "Hello World"
    rc, out, _ = run(capsys, "check", sample, "--strict")
    assert rc == 0 and "正确" in out


def test_set_delete_last_key_leaves_valid_empty_frontmatter(tmp_path, capsys):
    doc = Path(write(tmp_path / "t.md", "---\nonly: 1\n---\nbody\n"))
    rc, _, _ = run(capsys, "set", doc, "only", "--delete")
    assert rc == 0
    assert doc.read_text(encoding="utf-8") == "---\n---\nbody\n"
    assert get_json(capsys, doc) == {}
    rc, out, _ = run(capsys, "check", doc, "--strict")
    assert rc == 0 and "正确" in out


def test_set_value_and_delete_are_mutually_exclusive(tmp_path, capsys):
    doc = Path(write(tmp_path / "t.md", "---\ntitle: Old\n---\nbody\n"))
    before = doc.read_bytes()
    rc, _, err = run(capsys, "set", doc, "title", "New", "--delete")
    assert rc == 2 and "不能同时" in err
    rc, _, err = run(capsys, "set", doc, "title")
    assert rc == 2 and "缺少 VALUE" in err
    assert doc.read_bytes() == before


def test_set_delete_missing_key_errors_without_modifying(tmp_path, capsys):
    doc = Path(write(tmp_path / "t.md", "---\ntitle: Old\n---\nbody\n"))
    before = doc.read_bytes()
    rc, _, err = run(capsys, "set", doc, "nope", "--delete")
    assert rc == 1 and "键不存在" in err
    assert doc.read_bytes() == before


def test_set_roundtrip_all_types(tmp_path, capsys):
    doc = Path(write(tmp_path / "t.md", "body\n"))
    steps = [
        ("title", "A Title", False, "A Title"),
        ("num", "12", False, 12),
        ("real", "0.25", False, 0.25),
        ("ok", "true", False, True),
        ("tags", "[x, y]", False, ["x", "y"]),
        ("raw", "123", True, "123"),
        ("quoted", "has: colon", False, "has: colon"),
        ("empty", "", False, ""),
    ]
    for key, value, raw, _ in steps:
        argv = ["set", doc, key, value] + (["--raw"] if raw else [])
        rc, _, err = run(capsys, *argv)
        assert rc == 0, err
    data = get_json(capsys, doc)
    for key, _, _, expected in steps:
        assert data[key] == expected
    rc, out, _ = run(capsys, "check", doc, "--strict")
    assert rc == 0 and "正确" in out


def test_set_rewrites_nested_mapping_and_quotes(tmp_path, capsys):
    doc = Path(write(
        tmp_path / "t.md",
        "---\n"
        "author:\n"
        "  name: \"Alice\\nSmith\"\n"
        "  city: 'Xian'\n"
        "title: Old\n"
        "---\n"
        "body\n",
    ))
    rc, _, _ = run(capsys, "set", doc, "title", "New")
    assert rc == 0
    assert get_json(capsys, doc) == {
        "author": {"name": "Alice\nSmith", "city": "Xian"},
        "title": "New",
    }
    rc, out, _ = run(capsys, "check", doc, "--strict")
    assert rc == 0 and "正确" in out


def test_set_preserves_crlf(tmp_path, capsys):
    doc = tmp_path / "crlf.md"
    doc.write_bytes(b"---\r\ntitle: Old\r\ndraft: true\r\n---\r\n# Body\r\nline\r\n")
    rc, _, err = run(capsys, "set", doc, "title", "New")
    assert rc == 0, err
    raw = doc.read_bytes()
    assert b"title: New\r\n" in raw
    assert b"draft: true\r\n" in raw
    assert b"# Body\r\nline\r\n" in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")
    assert get_json(capsys, doc, "title") == "New"


def test_set_preserves_utf8_bom(tmp_path, capsys):
    doc = tmp_path / "bom.md"
    doc.write_bytes(b"\xef\xbb\xbf---\ntitle: Old\n---\nbody\n")
    rc, _, err = run(capsys, "set", doc, "title", "New")
    assert rc == 0, err
    raw = doc.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf---\n")
    assert b"title: New" in raw
    assert get_json(capsys, doc) == {"title": "New"}
    rc, out, _ = run(capsys, "check", doc, "--strict")
    assert rc == 0 and "正确" in out


def test_set_on_bom_file_without_frontmatter_keeps_bom(tmp_path, capsys):
    doc = tmp_path / "bom_plain.md"
    doc.write_bytes(b"\xef\xbb\xbf# Body\n")
    rc, _, _ = run(capsys, "set", doc, "title", "New")
    assert rc == 0
    raw = doc.read_bytes()
    assert raw == b"\xef\xbb\xbf---\ntitle: New\n---\n# Body\n"


def test_frontmatter_not_at_file_start_is_plain_text(tmp_path, capsys):
    doc = Path(write(
        tmp_path / "late.md",
        "# Heading\n\n---\ntitle: Not Frontmatter\n---\n",
    ))
    assert get_json(capsys, doc) == {}
    rc, _, err = run(capsys, "get", doc, "title")
    assert rc == 1 and "键不存在" in err
    rc, out, _ = run(capsys, "check", doc)
    assert rc == 0 and "无 frontmatter" in out

    rc, _, _ = run(capsys, "set", doc, "title", "Real")
    assert rc == 0
    text = doc.read_text(encoding="utf-8")
    assert text.startswith("---\ntitle: Real\n---\n# Heading\n\n---\n")
    assert get_json(capsys, doc) == {"title": "Real"}


# ---------------------------------------------------------------- check

def test_check_valid_and_no_frontmatter(tmp_path, capsys):
    good = Path(write(tmp_path / "good.md", "---\ntitle: ok\n---\nbody\n"))
    rc, out, _ = run(capsys, "check", good, "--strict")
    assert rc == 0 and "语法正确" in out

    plain = Path(write(tmp_path / "plain.md", "no frontmatter\n"))
    rc, out, _ = run(capsys, "check", plain, "--strict")
    assert rc == 0 and "无 frontmatter" in out


@pytest.mark.parametrize("body, fragment", [
    # 缩进无上级键
    ("---\ntitle: a\n  bad: b\n---\n", "非法缩进"),
    # 嵌套缩进不一致
    ("---\nauthor:\n    name: a\n  email: b\n---\n", "非法缩进"),
    # tab 缩进
    ("---\nauthor:\n\tname: a\n---\n", "tab"),
    # 未闭合双引号
    ('---\ntitle: "oops\n---\n', "引号未闭合"),
    # 未闭合单引号
    ("---\ntitle: 'oops\n---\n", "引号未闭合"),
    # 列表项未闭合
    ("---\ntags: [a, b\n---\n", "列表未闭合"),
    # 重复 key
    ("---\ntitle: a\ntitle: b\n---\n", "重复键"),
    # 嵌套重复 key
    ("---\nauthor:\n  name: a\n  name: b\n---\n", "重复键"),
    # 缺少冒号
    ("---\nnot a pair\n---\n", "无法解析"),
    # 列表与映射混用
    ("---\na:\n  - one\n  b: two\n---\n", "列表项下不能再嵌套"),
])
def test_check_reports_syntax_errors(tmp_path, capsys, body, fragment):
    doc = Path(write(tmp_path / "bad.md", body))
    rc, out, _ = run(capsys, "check", doc, "--strict")
    assert rc == 1
    assert "[问题]" in out and fragment in out
    rc, out, _ = run(capsys, "check", doc)
    assert rc == 0 and "[问题]" in out


def test_check_unclosed_frontmatter(tmp_path, capsys):
    doc = Path(write(tmp_path / "unclosed.md", "---\ntitle: a\nbody\n"))
    rc, out, _ = run(capsys, "check", doc, "--strict")
    assert rc == 1
    assert "未闭合" in out and "---" in out


def test_check_does_not_modify_file(tmp_path, capsys):
    doc = tmp_path / "bad.md"
    raw = b"---\r\ntitle: \"oops\r\n---\r\nbody\r\n"
    doc.write_bytes(raw)
    rc, out, _ = run(capsys, "check", doc, "--strict")
    assert rc == 1 and "引号未闭合" in out
    assert doc.read_bytes() == raw


def test_set_refuses_malformed_frontmatter_without_data_loss(tmp_path, capsys):
    doc = tmp_path / "bad.md"
    raw = b'---\ntitle: "oops\nother: 1\n---\nbody\n'
    doc.write_bytes(raw)
    rc, _, err = run(capsys, "set", doc, "other", "2")
    assert rc == 1 and "引号未闭合" in err
    assert doc.read_bytes() == raw


# ---------------------------------------------------------------- 错误处理

def test_missing_file_and_directory_clean_error(tmp_path, capsys):
    rc, _, err = run(capsys, "get", tmp_path / "missing.md")
    assert rc == 1 and "文件不存在" in err and "Traceback" not in err

    d = tmp_path / "sub"
    d.mkdir()
    rc, _, err = run(capsys, "set", d, "k", "v")
    assert rc == 1 and "不是文件" in err and "Traceback" not in err


def test_invalid_utf8_clean_error(tmp_path, capsys):
    doc = tmp_path / "bad_utf8.md"
    raw = b"\xff\xfe\x00broken"
    doc.write_bytes(raw)
    for argv in (["get", doc], ["check", doc, "--strict"], ["set", doc, "k", "v"]):
        rc, _, err = run(capsys, *argv)
        assert rc == 1 and "UTF-8" in err and "Traceback" not in err
    assert doc.read_bytes() == raw
