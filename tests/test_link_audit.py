"""Markdown 链接与资源完整性检查及修复（link_audit）。"""
import json
import sys

from conftest import load_script


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _touch(tmp_path, name, data=b"x"):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _run(mod, monkeypatch, capsys, *argv):
    monkeypatch.setattr(sys, "argv", [mod.__name__, *argv])
    rc = mod.main()
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _json(mod, monkeypatch, capsys, *argv):
    rc, out, err = _run(mod, monkeypatch, capsys, "--json", *argv)
    return rc, json.loads(out), err


# ---------------------------------------------------------------- 正常链接

def test_clean_links_images_anchors_and_references_have_no_errors(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    _touch(tmp_path, "assets/pic.png")
    _touch(tmp_path, "assets/my pic.png")
    _write(tmp_path, "guide.md", "# 指南\n\n## 安装 步骤\n\n正文。\n")
    main = _write(tmp_path, "main.md", """# 主文档

## 概述

[指南](guide.md)
[指南安装](guide.md#安装-步骤)
[带查询](guide.md?raw=1#安装-步骤)
[跳到概述](#概述)
![图](assets/pic.png)
![空 alt](assets/pic.png)
[空格图](<assets/my pic.png>)
[引用链接][ref]
[快捷][]
[站点](https://example.com/a?x=1#frag)
[重复一](guide.md) [重复二](guide.md)

[ref]: guide.md
[快捷]: guide.md#指南
""")
    rc, data, err = _json(la, monkeypatch, capsys, str(main))
    assert rc == 0 and err == ""
    assert data["scanned"] == 1
    assert data["errors"] == [] and data["warnings"] == []
    assert data["summary"] == {"error": 0, "warning": 0}


def test_heading_with_inline_code_and_link_slug(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    _write(tmp_path, "guide.md", "# 指南\n")
    md = _write(tmp_path, "a.md", """# 标题

## 使用 `foo` 的 [指南](guide.md)

[锚](#使用-foo-的-指南)
""")
    rc, data, _ = _json(la, monkeypatch, capsys, str(md))
    assert rc == 0
    assert data["errors"] == []


# ---------------------------------------------------------------- 各错误类别

def test_each_error_category_is_reported(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    _touch(tmp_path, "assets/pic.png")
    _write(tmp_path, "other.md", "# 其他\n\n正文。\n")
    md = _write(tmp_path, "a.md", """# 标题

[缺文件](missing.md)
![缺图](assets/none.png)
[同文件坏锚](#不存在)
[跨文件坏锚](other.md#没有这个)
[未定义][nope]
[坏外链](http://)
[拼错](htp://example.com)
[含空格](<https://exa mple.com>)
[绝对](/etc/passwd)
[反斜杠](assets\\pic.png)
[越界](../outside.md)
""")
    rc, data, _ = _json(la, monkeypatch, capsys, str(md))
    assert rc == 0                              # 默认不因 error 改退出码
    codes = [f["code"] for f in data["errors"]]
    assert codes.count("broken_file") >= 2
    assert codes.count("broken_anchor") == 2
    assert codes.count("undefined_ref") == 1
    assert codes.count("bad_url") == 3
    assert "unsafe_path" in [f["code"] for f in data["warnings"]]
    assert data["summary"]["error"] == len(data["errors"])
    assert data["summary"]["warning"] == len(data["warnings"])
    for item in data["errors"] + data["warnings"]:
        assert set(item) == {"file", "line", "kind", "target", "code", "message"}
        assert item["file"].endswith("a.md")
        assert isinstance(item["line"], int) and item["line"] >= 1


def test_broken_anchor_reports_same_and_cross_file(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    _write(tmp_path, "target.md", "# 存在的标题\n")
    md = _write(tmp_path, "a.md", "# 本地\n\n[同](#missing)\n[跨](target.md#nope)\n")
    rc, data, _ = _json(la, monkeypatch, capsys, str(md))
    anchors = [f for f in data["errors"] if f["code"] == "broken_anchor"]
    assert len(anchors) == 2
    assert {a["target"] for a in anchors} == {"#missing", "target.md#nope"}


# ---------------------------------------------------------------- 代码块与 slug

def test_fenced_and_inline_code_examples_are_skipped(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    md = _write(tmp_path, "a.md", """# 标题

```md
[假的](missing.md)
![假图](nope.png)
[假锚](#nowhere)
```

~~~
[也是假的](missing2.md)
~~~

行内 `[也假](missing.md)` 和 ``![图](none.png)`` 示例。

[锚](#标题)
""")
    rc, data, _ = _json(la, monkeypatch, capsys, str(md))
    assert rc == 0
    assert data["errors"] == [] and data["warnings"] == []


def test_chinese_and_duplicate_heading_slugs(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    md = _write(tmp_path, "a.md", """# 中文 标题！

## 中文 标题！

[锚1](#中文-标题)
[锚2](#中文-标题-1)
[坏锚](#中文-标题-2)
""")
    rc, data, _ = _json(la, monkeypatch, capsys, str(md))
    assert [f["code"] for f in data["errors"]] == ["broken_anchor"]
    assert data["errors"][0]["line"] == 7


def test_fenced_hash_is_not_a_heading(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    md = _write(tmp_path, "a.md", """```
# fake heading
```

[锚](#fake-heading)
""")
    rc, data, _ = _json(la, monkeypatch, capsys, str(md))
    assert [f["code"] for f in data["errors"]] == ["broken_anchor"]


# ---------------------------------------------------------------- 选项与退出码

def test_check_exit_code_and_default_exit_code(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    bad = _write(tmp_path, "bad.md", "# 标题\n\n[坏](missing.md)\n")
    clean = _write(tmp_path, "clean.md", "# 标题\n\n正文。\n")

    rc, _, _ = _run(la, monkeypatch, capsys, str(bad))
    assert rc == 0
    rc, _, _ = _run(la, monkeypatch, capsys, str(bad), "--check")
    assert rc == 1
    rc, _, _ = _run(la, monkeypatch, capsys, str(clean), "--check")
    assert rc == 0


def test_skip_external_skips_url_checks(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    md = _write(tmp_path, "a.md", "# 标题\n\n[坏](http://)\n[拼错](htp://example.com)\n")
    rc, data, _ = _json(la, monkeypatch, capsys, str(md))
    assert len(data["errors"]) == 2
    rc, data, _ = _json(la, monkeypatch, capsys, str(md), "--skip-external")
    assert data["errors"] == [] and data["warnings"] == []


def test_recursive_ignore_and_default_skipped_dirs(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    _write(tmp_path, "a.md", "# A\n\n[坏](missing.md)\n")
    _write(tmp_path, "b.md", "# B\n\n正文。\n")
    _write(tmp_path, "sub/c.md", "# C\n\n[坏](missing.md)\n")
    _write(tmp_path, "drafts/e.md", "# E\n\n[坏](missing.md)\n")
    _write(tmp_path, "_private/d.md", "# D\n\n[坏](missing.md)\n")

    rc, data, _ = _json(la, monkeypatch, capsys, str(tmp_path))
    assert data["scanned"] == 2
    assert data["summary"]["error"] == 1

    rc, data, _ = _json(la, monkeypatch, capsys, str(tmp_path), "--recursive")
    assert data["scanned"] == 4
    assert data["summary"]["error"] == 3
    assert not any("_private" in f["file"] for f in data["errors"])

    rc, data, _ = _json(la, monkeypatch, capsys, str(tmp_path), "--recursive",
                        "--ignore", "drafts/*")
    assert data["scanned"] == 3
    assert data["summary"]["error"] == 2
    assert not any("drafts" in f["file"] for f in data["errors"])


def test_human_output_contains_summary(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    md = _write(tmp_path, "a.md", "# T\n\n[坏](missing.md)\n[绝对](/x)\n")
    rc, out, _ = _run(la, monkeypatch, capsys, str(md))
    assert rc == 0
    assert "broken_file" in out and "unsafe_path" in out
    assert "error 1" in out and "warning 1" in out


# ---------------------------------------------------------------- --fix

def test_fix_normalizes_backslash_percent_and_case_idempotent(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    _touch(tmp_path, "assets/pic.png")
    _write(tmp_path, "Guide.md", "# 指南\n")
    _write(tmp_path, "My File.md", "# 空格\n")
    md = tmp_path / "a.md"
    md.write_bytes((
        "# 主\r\n\r\n"
        "![图](assets\\pic.png)\r\n"
        "[文档](guide.md)\r\n"
        "[空格](My%20File.md)\r\n"
    ).encode("utf-8"))

    rc, out, _ = _run(la, monkeypatch, capsys, str(md), "--fix", "--check")
    assert rc == 0
    assert "[fix]" in out
    raw = md.read_bytes()
    assert b"\r\n" in raw and raw.count(b"\n") == raw.count(b"\r\n")   # 保留 CRLF
    text = raw.decode("utf-8")
    assert "assets\\pic.png" not in text
    assert "![图](assets/pic.png)" in text
    assert "[文档](Guide.md)" in text
    assert "[空格](My File.md)" in text

    rc, out2, _ = _run(la, monkeypatch, capsys, str(md), "--fix", "--check")
    assert rc == 0
    assert "[fix]" not in out2
    assert md.read_bytes() == raw                                      # 幂等


def test_fix_leaves_unfixable_and_check_exits_1(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    md = _write(tmp_path, "a.md", "# 标题\n\n[坏](missing.md)\n")
    before = md.read_bytes()
    rc, out, _ = _run(la, monkeypatch, capsys, str(md), "--fix", "--check")
    assert rc == 1
    assert "broken_file" in out and "missing.md" in out
    assert "[fix]" not in out
    assert md.read_bytes() == before


# ---------------------------------------------------------------- 边界输入

def test_missing_path_and_non_md_clean_error(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    rc, _, err = _run(la, monkeypatch, capsys, str(tmp_path / "missing.md"))
    assert rc == 1 and "不存在" in err and "Traceback" not in err

    txt = _write(tmp_path, "a.txt", "plain text")
    rc, _, err = _run(la, monkeypatch, capsys, str(txt))
    assert rc == 1 and "不是 Markdown" in err and "Traceback" not in err


def test_empty_file_does_not_crash(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    empty = _write(tmp_path, "empty.md", "")
    rc, data, err = _json(la, monkeypatch, capsys, str(empty))
    assert rc == 0 and err == ""
    assert data["scanned"] == 1
    assert data["errors"] == [] and data["warnings"] == []


def test_no_heading_document_still_checks_anchor(tmp_path, monkeypatch, capsys):
    la = load_script("link_audit")
    md = _write(tmp_path, "a.md", "正文没有标题。\n\n[锚](#任何)\n")
    rc, data, _ = _json(la, monkeypatch, capsys, str(md))
    assert rc == 0
    assert [f["code"] for f in data["errors"]] == ["broken_anchor"]
