"""md_rewrite：Markdown 批量替换与重写规则引擎（全部用 tmp_path 合成样例）。"""
import json

import pytest

from conftest import load_script


def _write(tmp_path, name, text, encoding="utf-8", newline="\n"):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding=encoding, newline=newline) as fh:
        fh.write(text)
    return p


def _run(mod, capsys, *argv):
    rc = mod.main(list(argv))
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _json_out(out):
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1
    return json.loads(lines[0])


# ---------------------------------------------------------------- 替换语义

def test_literal_replace_dry_run_counts(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "hello world hello\n")
    before = p.read_bytes()
    rc, out, err = _run(mod, capsys, str(p), "--replace", "hello=hi", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["changed"] == 1
    assert data["replacements"] == 2
    assert data["files"] == [{"path": "a.md", "replacements": 2, "changed": True}]
    assert data["applied"] is False
    assert data["backup"] is None
    assert p.read_bytes() == before
    assert "2 处替换" in err


def test_regex_replace_with_backreference(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "x=1 y=22\n")
    rc, out, _ = _run(mod, capsys, str(p), "--regex", r"(\w+)\W(\d+)=\2=\1", "--apply", "--json")
    assert rc == 0
    assert _json_out(out)["replacements"] == 2
    assert p.read_text(encoding="utf-8") == "1=x 22=y\n"


def test_rules_file_then_cli_order_and_disabled(tmp_path, capsys):
    mod = load_script("md_rewrite")
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps({"rules": [
        {"type": "literal", "find": "A", "replace": "B"},
        {"type": "literal", "find": "B", "replace": "C", "enabled": False},
        {"type": "regex", "find": r"(\d+)", "replace": r"[\1]"},
    ]}), encoding="utf-8")
    p = _write(tmp_path, "a.md", "A 12\n")
    rc, out, _ = _run(mod, capsys, str(p), "--rules", str(rules),
                       "--replace", "B=D", "--apply", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["replacements"] == 3
    # 文件规则 A->B（B->C 被禁用）随后 CLI B->D，最后正则 [\d+]
    assert p.read_text(encoding="utf-8") == "D [12]\n"


def test_cli_rules_preserve_command_line_order(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "A\n")
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "A=B", "--replace", "B=C", "--json")
    assert rc == 0 and _json_out(out)["replacements"] == 2
    assert p.read_text(encoding="utf-8") == "A\n"

    p2 = _write(tmp_path, "b.md", "A\n")
    rc, out, _ = _run(mod, capsys, str(p2), "--replace", "B=C", "--replace", "A=B", "--json")
    assert rc == 0 and _json_out(out)["replacements"] == 1


def test_duplicate_and_overlapping_literal_rules(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "aaaa\n")
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "aa=b", "--replace", "aa=b", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["replacements"] == 2
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "aa=b", "--replace", "aa=b",
                      "--apply", "--json")
    assert rc == 0
    assert p.read_text(encoding="utf-8") == "bb\n"


def test_equals_backslash_and_delete_replacement(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "a b\n")
    rc, out, _ = _run(mod, capsys, str(p), "--replace", r"a=x=y\z", "--replace", "b=",
                      "--apply", "--json")
    assert rc == 0
    assert p.read_text(encoding="utf-8") == "x=y\\z \n"
    assert _json_out(out)["replacements"] == 2


def test_regex_zero_width_match_is_finite(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "a\nb\n")
    rc, out, _ = _run(mod, capsys, str(p), "--regex", "^" + "=>> ", "--apply", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["replacements"] == 2
    assert p.read_text(encoding="utf-8") == ">> a\n>> b\n"


# ---------------------------------------------------------------- 输出与退出码

def test_diff_preview_and_fail_on_change(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "OLD line\nkeep\n")
    before = p.read_bytes()
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "OLD=NEW", "--diff", "--fail-on-change")
    assert rc == 2
    assert p.read_bytes() == before
    assert any(ln.startswith("-OLD line") for ln in out.splitlines())
    assert any(ln.startswith("+NEW line") for ln in out.splitlines())
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "NOPE=X", "--fail-on-change")
    assert rc == 0


def test_json_stdout_single_line_and_report(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "OLD\n")
    report = tmp_path / "out" / "report.json"
    report.parent.mkdir()
    rc, out, err = _run(mod, capsys, str(p), "--replace", "OLD=NEW", "--diff",
                        "--json", "--report", str(report))
    assert rc == 0
    data = _json_out(out)
    assert set(data) == {"scanned", "changed", "replacements", "applied", "backup", "files", "skipped"}
    assert json.loads(report.read_text(encoding="utf-8")) == data
    assert "-OLD" in err and "+NEW" in err
    assert "-OLD" not in out


# ---------------------------------------------------------------- apply 与备份

def test_apply_backup_structure_and_idempotent(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "docs"
    a = _write(root, "a.md", "OLD a\n")
    b = _write(root, "sub/b.md", "OLD b\n")
    orig_a, orig_b = a.read_bytes(), b.read_bytes()
    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--recursive",
                      "--apply", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["applied"] is True
    assert data["changed"] == 2
    assert a.read_text(encoding="utf-8") == "NEW a\n"
    assert b.read_text(encoding="utf-8") == "NEW b\n"
    backup_root = root / "_md_rewrite_backup"
    dirs = [d for d in backup_root.iterdir() if d.is_dir()]
    assert len(dirs) == 1
    assert data["backup"] == str(dirs[0])
    assert (dirs[0] / "a.md").read_bytes() == orig_a
    assert (dirs[0] / "sub/b.md").read_bytes() == orig_b

    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--recursive",
                      "--apply", "--json")
    assert rc == 0
    data2 = _json_out(out)
    assert data2["changed"] == 0
    assert data2["backup"] is None
    assert len([d for d in backup_root.iterdir() if d.is_dir()]) == 1


def test_apply_custom_backup_dir_and_report(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "src/a.md", "旧\n")
    orig = p.read_bytes()
    bak = tmp_path / "mybak"
    rc, out, _ = _run(mod, capsys, str(tmp_path / "src"), "--replace", "旧=新",
                      "--apply", "--backup", str(bak), "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["backup"] == str(bak)
    assert (bak / "a.md").read_bytes() == orig
    assert p.read_text(encoding="utf-8") == "新\n"


def test_no_change_does_not_create_backup(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "docs"
    _write(root, "a.md", "nothing\n")
    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--apply", "--json")
    assert rc == 0
    assert _json_out(out)["changed"] == 0
    assert not (root / "_md_rewrite_backup").exists()


# ---------------------------------------------------------------- 代码保护

def test_code_fences_and_inline_code_protected(tmp_path, capsys):
    mod = load_script("md_rewrite")
    text = (
        "OLD prose\n"
        "`OLD` inline OLD\n"
        "```OLD_LANG\n"
        "OLD in fence\n"
        "```\n"
        "~~~\n"
        "# OLD heading\n"
        "~~~\n"
        "tail OLD\n"
    )
    p = _write(tmp_path, "a.md", text)
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "OLD=NEW", "--apply", "--json")
    assert rc == 0
    assert p.read_text(encoding="utf-8") == (
        "NEW prose\n"
        "`OLD` inline NEW\n"
        "```OLD_LANG\n"
        "OLD in fence\n"
        "```\n"
        "~~~\n"
        "# OLD heading\n"
        "~~~\n"
        "tail NEW\n"
    )


def test_include_code_rewrites_everything(tmp_path, capsys):
    mod = load_script("md_rewrite")
    text = "OLD\n```OLD\nOLD\n```\n`OLD`\n"
    p = _write(tmp_path, "a.md", text)
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "OLD=NEW", "--include-code",
                      "--apply", "--json")
    assert rc == 0
    assert p.read_text(encoding="utf-8") == "NEW\n```NEW\nNEW\n```\n`NEW`\n"
    assert _json_out(out)["replacements"] == 4


# ---------------------------------------------------------------- 扫描与过滤

def test_recursive_and_non_recursive(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "docs"
    _write(root, "a.md", "OLD\n")
    _write(root, "sub/b.md", "OLD\n")
    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["scanned"] == 1
    assert [f["path"] for f in data["files"]] == ["a.md"]

    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--recursive", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["scanned"] == 2
    assert [f["path"] for f in data["files"]] == ["a.md", "sub/b.md"]


def test_ext_case_insensitive_and_override(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "docs"
    _write(root, "a.MD", "OLD\n")
    _write(root, "b.markdown", "OLD\n")
    _write(root, "c.txt", "OLD\n")
    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--json")
    assert rc == 0
    assert [f["path"] for f in _json_out(out)["files"]] == ["a.MD", "b.markdown"]

    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--ext", ".txt", "--json")
    assert rc == 0
    assert [f["path"] for f in _json_out(out)["files"]] == ["c.txt"]


def test_ignore_underscore_git_and_backup_dirs(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "docs"
    _write(root, "a.md", "OLD\n")
    _write(root, "skip/b.md", "OLD\n")
    _write(root, "_draft/c.md", "OLD\n")
    _write(root, ".git/d.md", "OLD\n")
    _write(root, "_md_rewrite_backup/old/e.md", "OLD\n")
    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--recursive",
                      "--ignore", "skip/*", "--ignore", "nomatch/*", "--json")
    assert rc == 0
    data = _json_out(out)
    assert [f["path"] for f in data["files"]] == ["a.md"]


def test_max_files_limit(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "docs"
    _write(root, "a.md", "OLD\n")
    _write(root, "b.md", "OLD\n")
    rc, out, err = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--max-files", "1")
    assert rc == 1
    assert "max-files" in err
    assert (root / "a.md").read_text(encoding="utf-8") == "OLD\n"


def test_max_chars_skip_and_invalid_values(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "docs"
    _write(root, "small.md", "OLD\n")
    _write(root, "big.md", "OLD" * 20 + "\n")
    rc, out, _ = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--max-chars", "10", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data["scanned"] == 2
    assert data["skipped"] == ["big.md"]

    rc, out, err = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--max-chars", "0")
    assert rc == 1
    assert "--max-chars" in err
    rc, out, err = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--max-chars", "-5")
    assert rc == 1


# ---------------------------------------------------------------- 编码与行尾

def test_crlf_preserved_and_chinese_replaced(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "旧内容\r\n第二行\r\n", newline="")
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "旧=新", "--apply", "--json")
    assert rc == 0
    raw = p.read_bytes()
    assert raw == "新内容\r\n第二行\r\n".encode("utf-8")
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0


def test_lf_preserved(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "OLD\nline\n", newline="")
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "OLD=NEW", "--apply", "--json")
    assert rc == 0
    assert p.read_bytes() == b"NEW\nline\n"


def test_bom_stripped_with_hint(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "OLD\r\n", encoding="utf-8-sig", newline="")
    assert p.read_bytes().startswith(b"\xef\xbb\xbf")
    rc, out, err = _run(mod, capsys, str(p), "--replace", "OLD=NEW")
    assert rc == 0
    assert "BOM" in out
    assert p.read_bytes().startswith(b"\xef\xbb\xbf")
    rc, out, err = _run(mod, capsys, str(p), "--replace", "OLD=NEW", "--apply", "--json")
    assert rc == 0
    raw = p.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw == b"NEW\r\n"


# ---------------------------------------------------------------- 错误路径

def test_missing_path_and_non_md_file(tmp_path, capsys):
    mod = load_script("md_rewrite")
    rc, out, err = _run(mod, capsys, str(tmp_path / "nope.md"), "--replace", "a=b")
    assert rc == 1
    assert "不存在" in err
    txt = _write(tmp_path, "x.txt", "a\n")
    rc, out, err = _run(mod, capsys, str(txt), "--replace", "a=b")
    assert rc == 1
    assert "Markdown" in err


def test_no_rules_error(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "a\n")
    rc, out, err = _run(mod, capsys, str(p))
    assert rc == 1
    assert "至少需要一条规则" in err


@pytest.mark.parametrize("rules_content", [
    "{not json",
    json.dumps({"rules": [{"type": "bogus", "find": "a", "replace": "b"}]}),
    json.dumps({"rules": [{"type": "literal", "find": "", "replace": "b"}]}),
    json.dumps({"rules": [{"type": "regex", "find": "(", "replace": "b"}]}),
    json.dumps({"rules": "oops"}),
])
def test_invalid_rules_file_aborts_cleanly(tmp_path, capsys, rules_content):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "OLD\n")
    rules = tmp_path / "rules.json"
    rules.write_text(rules_content, encoding="utf-8")
    rc, out, err = _run(mod, capsys, str(p), "--rules", str(rules), "--apply")
    assert rc == 1
    assert err.strip()
    assert p.read_text(encoding="utf-8") == "OLD\n"
    assert not (tmp_path / "_md_rewrite_backup").exists()


def test_bad_cli_rule_syntax_and_empty_find(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "a\n")
    rc, out, err = _run(mod, capsys, str(p), "--replace", "noequal")
    assert rc == 1
    rc, out, err = _run(mod, capsys, str(p), "--replace", "=x")
    assert rc == 1
    rc, out, err = _run(mod, capsys, str(p), "--regex", "=x")
    assert rc == 1
    assert p.read_text(encoding="utf-8") == "a\n"


def test_invalid_utf8_aborts_all_writes(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "docs"
    good = _write(root, "a.md", "OLD\n")
    bad = root / "b.md"
    bad.write_bytes(b"OLD \xff\xfe\n")
    rc, out, err = _run(mod, capsys, str(root), "--replace", "OLD=NEW", "--apply")
    assert rc == 1
    assert "UTF-8" in err
    assert good.read_text(encoding="utf-8") == "OLD\n"
    assert bad.read_bytes() == b"OLD \xff\xfe\n"
    assert not (root / "_md_rewrite_backup").exists()


def test_empty_directory_scanned_zero(tmp_path, capsys):
    mod = load_script("md_rewrite")
    root = tmp_path / "empty"
    root.mkdir()
    rc, out, _ = _run(mod, capsys, str(root), "--replace", "a=b", "--json")
    assert rc == 0
    data = _json_out(out)
    assert data == {
        "scanned": 0, "changed": 0, "replacements": 0, "applied": False,
        "backup": None, "files": [], "skipped": [],
    }


def test_backup_path_is_existing_file(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "OLD\n")
    existing = _write(tmp_path, "backupfile", "x")
    rc, out, err = _run(mod, capsys, str(p), "--replace", "OLD=NEW", "--apply",
                        "--backup", str(existing))
    assert rc == 1
    assert "已有文件" in err
    assert p.read_text(encoding="utf-8") == "OLD\n"


def test_single_file_uses_parent_backup_dir(tmp_path, capsys):
    mod = load_script("md_rewrite")
    p = _write(tmp_path, "a.md", "OLD\n")
    rc, out, _ = _run(mod, capsys, str(p), "--replace", "OLD=NEW", "--apply", "--json")
    assert rc == 0
    backup_root = tmp_path / "_md_rewrite_backup"
    dirs = [d for d in backup_root.iterdir() if d.is_dir()]
    assert len(dirs) == 1
    assert (dirs[0] / "a.md").read_bytes() == b"OLD\n"


def test_atomic_write_preserves_mode(tmp_path):
    """回归 #57：原子写回保留原权限。"""
    import os as _os
    import stat as _stat
    mod = load_script("md_rewrite")
    f = tmp_path / "a.md"
    f.write_text("old\n", encoding="utf-8")
    _os.chmod(f, 0o640)
    mod.atomic_write_bytes(str(f), b"new\n")
    assert f.read_bytes() == b"new\n"
    assert _stat.S_IMODE(_os.stat(f).st_mode) == 0o640
