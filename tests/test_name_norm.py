# -*- coding: utf-8 -*-
"""文件名规范化（name_norm）：规范化规则、dry-run/apply、碰撞保护、映射与边界。"""
import json

from conftest import load_script


# ---------------------------------------------------------------- 规范化规则

def test_fullwidth_and_whitespace_and_punctuation():
    mod = load_script("name_norm")
    assert mod.normalize_name("Ｆｕｌｌ　Ｗｉｄｔｈ！.md") == "Full-Width!.md"
    assert mod.normalize_name("报告　２０２４　🎉.md") == "报告-2024-🎉.md"


def test_illegal_chars_and_controls_removed():
    mod = load_script("name_norm")
    assert mod.normalize_name('a<>:"/\\|?*b\x01c.md') == "abc.md"


def test_only_illegal_chars_falls_back_to_unnamed():
    mod = load_script("name_norm")
    assert mod.normalize_name("???***.md") == "unnamed.md"
    assert mod.normalize_name("----_.md") == "unnamed.md"


def test_consecutive_separators_collapse_and_strip():
    mod = load_script("name_norm")
    assert mod.normalize_name("  --a___  b  -.md") == "a-b.md"
    assert mod.normalize_name("a  b_- c.md", connector="_") == "a_b_c.md"
    assert mod.normalize_name("a  b_- c.md", connector=" ") == "a b c.md"


def test_ascii_lower_only_touches_ascii():
    mod = load_script("name_norm")
    assert mod.normalize_name("ReadMe 中文.md") == "ReadMe-中文.md"
    assert mod.normalize_name("ReadMe 中文.md", ascii_lower=True) == "readme-中文.md"


def test_max_stem_truncates_without_trailing_separator():
    mod = load_script("name_norm")
    assert mod.normalize_name("abcdefghij.md", max_stem=5) == "abcde.md"
    assert mod.normalize_name("abcd-efgh.md", max_stem=5) == "abcd.md"
    assert mod.normalize_name("abcdef.md", max_stem=1) == "a.md"


def test_double_extension_and_no_extension():
    mod = load_script("name_norm")
    assert mod.normalize_name("archive  name.tar.gz") == "archive-name.tar.gz"
    assert mod.normalize_name("noext  file") == "noext-file"


def test_idempotent_normalization():
    mod = load_script("name_norm")
    once = mod.normalize_name("Ａ  B_.md", ascii_lower=True)
    assert mod.normalize_name(once, ascii_lower=True) == once


# ---------------------------------------------------------------- 计划与执行

def test_dry_run_does_not_touch_disk_and_apply_preserves_bytes(tmp_path):
    payload = b"\xef\xbb\xbf# Title\r\n\r\nbody\x00bytes\r\n"
    old = tmp_path / "a  b.md"
    old.write_bytes(payload)
    mod = load_script("name_norm")

    assert mod.main([str(tmp_path)]) == 0
    assert old.exists() and not (tmp_path / "a-b.md").exists()

    assert mod.main([str(tmp_path), "--apply"]) == 0
    new = tmp_path / "a-b.md"
    assert not old.exists() and new.exists()
    assert new.read_bytes() == payload

    assert mod.main([str(tmp_path), "--apply"]) == 0
    assert new.read_bytes() == payload


def test_apply_second_run_is_idempotent_json(tmp_path, capsys):
    (tmp_path / "a  b.md").write_text("x", encoding="utf-8")
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path), "--apply", "--json"]) == 0
    capsys.readouterr()
    assert mod.main([str(tmp_path), "--apply", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["rename"] == 0
    assert data["summary"]["keep"] == 1


def test_collision_blocks_all_renames_even_with_apply(tmp_path, capsys):
    a = tmp_path / "a  b.md"
    b = tmp_path / "a--b.md"
    c = tmp_path / "c  d.md"
    for p in (a, b, c):
        p.write_text(p.name, encoding="utf-8")
    mod = load_script("name_norm")
    rc = mod.main([str(tmp_path), "--apply", "--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 1
    assert data["summary"]["collision"] == 2
    assert a.exists() and b.exists() and c.exists()
    assert not (tmp_path / "c-d.md").exists()
    assert not (tmp_path / "a-b.md").exists()


def test_collision_human_output_reports_both_paths(tmp_path, capsys):
    (tmp_path / "a  b.md").write_text("1", encoding="utf-8")
    (tmp_path / "a--b.md").write_text("2", encoding="utf-8")
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "collision" in out and "a  b.md" in out and "a--b.md" in out


def test_existing_target_marks_exists_and_skips(tmp_path):
    (tmp_path / "a-b.md").write_text("keep", encoding="utf-8")
    src = tmp_path / "a  b.md"
    src.write_text("src", encoding="utf-8")
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path), "--apply"]) == 0
    assert src.exists() and (tmp_path / "a-b.md").read_text(encoding="utf-8") == "keep"


def test_same_name_in_different_dirs_is_not_collision(tmp_path):
    sub1 = tmp_path / "sub1"
    sub2 = tmp_path / "sub2"
    sub1.mkdir()
    sub2.mkdir()
    f1 = sub1 / "a  b.md"
    f2 = sub2 / "a  b.md"
    f1.write_text("1", encoding="utf-8")
    f2.write_text("2", encoding="utf-8")
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path), "--recursive", "--apply"]) == 0
    assert (sub1 / "a-b.md").exists() and (sub2 / "a-b.md").exists()
    assert not f1.exists() and not f2.exists()


def test_case_only_rename(tmp_path):
    src = tmp_path / "ReadMe.md"
    src.write_text("content", encoding="utf-8")
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path), "--ascii-lower", "--apply"]) == 0
    names = [p.name for p in tmp_path.iterdir()]
    assert names == ["readme.md"]
    assert (tmp_path / "readme.md").read_text(encoding="utf-8") == "content"


# ---------------------------------------------------------------- 扫描范围与选项

def test_recursive_non_recursive_ext_and_ignore_json(tmp_path, capsys):
    (tmp_path / "Top  File.md").write_text("1", encoding="utf-8")
    (tmp_path / "skip  me.py").write_text("2", encoding="utf-8")
    (tmp_path / "ign  ore.md").write_text("2", encoding="utf-8")
    (tmp_path / "Upper  Case.MD").write_text("2", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "Sub  File.md").write_text("3", encoding="utf-8")

    mod = load_script("name_norm")
    assert mod.main([str(tmp_path), "--json", "--ignore", "ign*"]) == 0
    data = json.loads(capsys.readouterr().out)
    olds = [item["old"] for item in data["plan"]]
    assert "Top  File.md" in olds and "Upper  Case.MD" in olds
    assert "skip  me.py" not in olds and "ign  ore.md" not in olds
    assert "Sub  File.md" not in olds

    assert mod.main([str(tmp_path), "--json", "--recursive", "--ignore", "ign*"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert any(item["old"] == "Sub  File.md" and item["rel_dir"] == "sub" for item in data["plan"])


def test_space_underscore_ascii_lower_and_map(tmp_path):
    (tmp_path / "A  B.md").write_text("1", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "C  D.md").write_text("2", encoding="utf-8")
    map_file = tmp_path / "out" / "map.json"

    mod = load_script("name_norm")
    rc = mod.main([str(tmp_path), "--recursive", "--space", "_", "--ascii-lower",
                   "--apply", "--map", str(map_file)])
    assert rc == 0
    assert (tmp_path / "a_b.md").exists()
    assert (sub / "c_d.md").exists()
    mapping = json.loads(map_file.read_text(encoding="utf-8"))
    assert mapping == {"A  B.md": "a_b.md", "sub/C  D.md": "sub/c_d.md"}


def test_skip_underscore_dir_git_dir_and_symlinks(tmp_path):
    keep = tmp_path / "_drafts"
    keep.mkdir()
    (keep / "a  b.md").write_text("1", encoding="utf-8")
    git = tmp_path / ".git"
    git.mkdir()
    (git / "c  d.md").write_text("1", encoding="utf-8")
    real = tmp_path / "Real  File.md"
    real.write_text("1", encoding="utf-8")
    anchor = tmp_path / "anchor.bin"
    anchor.write_text("anchor", encoding="utf-8")
    link = tmp_path / "Link  File.md"
    try:
        link.symlink_to(anchor)
    except (OSError, NotImplementedError):
        link = None
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path), "--recursive", "--apply"]) == 0
    assert (keep / "a  b.md").exists()
    assert (git / "c  d.md").exists()
    assert (tmp_path / "Real-File.md").exists()
    if link is not None:
        assert link.is_symlink() and link.name == "Link  File.md" and link.exists()


# ---------------------------------------------------------------- 边界与报错

def test_empty_dir_ok(tmp_path, capsys):
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "扫描 0" in out


def test_missing_or_non_directory_clean_error(tmp_path, capsys):
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path / "missing")]) == 1
    err = capsys.readouterr().err
    assert "目录不存在" in err and "Traceback" not in err

    f = tmp_path / "a.md"
    f.write_text("x", encoding="utf-8")
    assert mod.main([str(f)]) == 1
    err = capsys.readouterr().err
    assert "不是目录" in err and "Traceback" not in err


def test_invalid_space_and_max_stem_clean_error(tmp_path, capsys):
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path), "--space", "*"]) == 1
    err = capsys.readouterr().err
    assert "--space" in err and "Traceback" not in err
    assert mod.main([str(tmp_path), "--max-stem", "0"]) == 1
    err = capsys.readouterr().err
    assert "--max-stem" in err and "Traceback" not in err


def test_json_schema(tmp_path, capsys):
    (tmp_path / "a  b.md").write_text("1", encoding="utf-8")
    mod = load_script("name_norm")
    assert mod.main([str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["scanned"] == 1
    assert data["summary"] == {"rename": 1, "keep": 0, "collision": 0, "exists": 0}
    assert data["plan"] == [{"old": "a  b.md", "new": "a-b.md", "status": "rename", "rel_dir": ""}]
