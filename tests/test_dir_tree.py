"""目录树与文件清单生成器 dir_tree：树连接符、过滤、汇总、JSON/CSV 导出与边界。"""
import builtins
import csv
import hashlib
import json
import os
from pathlib import Path

import pytest

from conftest import load_script


@pytest.fixture
def mod():
    return load_script("dir_tree")


def run(mod, capsys, *args):
    rc = mod.main([str(a) for a in args])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def write(root, rel, content=b"x"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        p.write_text(content, encoding="utf-8")
    else:
        p.write_bytes(content)
    return p


@pytest.fixture
def sample_tree(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    write(root, "a.md", b"# A\n")
    write(root, "sub/b.md", b"# B\n")
    write(root, "sub/deep/c.txt", b"hello")
    write(root, "z.txt", b"z" * 100)
    (root / "empty").mkdir()
    return root


def test_tree_connectors_and_depth(tmp_path, sample_tree, mod, capsys):
    rc, out, err = run(mod, capsys, sample_tree, "--no-report")
    assert rc == 0 and err == ""
    assert out.splitlines() == [
        "proj/",
        "├── a.md",
        "├── empty/",
        "├── sub/",
        "│   ├── b.md",
        "│   └── deep/",
        "│       └── c.txt",
        "└── z.txt",
    ]

    rc, out, _ = run(mod, capsys, sample_tree, "--depth", 1, "--no-report")
    assert rc == 0
    assert out.splitlines() == [
        "proj/",
        "├── a.md",
        "├── empty/",
        "├── sub/",
        "└── z.txt",
    ]

    rc, out, _ = run(mod, capsys, sample_tree, "--depth", 2, "--no-report")
    assert rc == 0
    assert out.splitlines() == [
        "proj/",
        "├── a.md",
        "├── empty/",
        "├── sub/",
        "│   ├── b.md",
        "│   └── deep/",
        "└── z.txt",
    ]


def test_dirs_only_and_files_only(sample_tree, mod, capsys):
    rc, out, _ = run(mod, capsys, sample_tree, "--dirs-only", "--no-report")
    assert rc == 0
    assert out.splitlines() == [
        "proj/",
        "├── empty/",
        "└── sub/",
        "    └── deep/",
    ]
    assert "a.md" not in out

    rc, out, _ = run(mod, capsys, sample_tree, "--files-only", "--no-report")
    assert rc == 0
    assert out.splitlines() == [
        "proj/",
        "├── a.md",
        "├── sub/b.md",
        "├── sub/deep/c.txt",
        "└── z.txt",
    ]
    assert "empty/" not in out
    assert "sub/" not in out.splitlines()


def test_show_size_and_mtime(sample_tree, mod, capsys):
    rc, out, _ = run(mod, capsys, sample_tree, "--show-size", "--show-mtime", "--no-report")
    assert rc == 0
    lines = out.splitlines()
    assert lines[1].startswith("├── a.md (4 B) ")
    assert lines[-1].startswith("└── z.txt (100 B) ")
    # 修改时间附在文件后，格式 YYYY-MM-DD
    date_part = lines[-1].split()[-1]
    assert len(date_part) == 10 and date_part[4] == "-" and date_part[7] == "-"
    assert "empty/" in lines[2] and "(" not in lines[2]


def test_ext_filter_case_insensitive(tmp_path, mod, capsys):
    root = tmp_path / "docs"
    root.mkdir()
    write(root, "A.MD", b"a")
    write(root, "b.markdown", b"bb")
    write(root, "c.txt", b"ccc")
    write(root, "sub/d.Md", b"dddd")
    rc, out, _ = run(mod, capsys, root, "--ext", "md,.markdown", "--no-report")
    assert rc == 0
    assert "A.MD" in out and "b.markdown" in out and "d.Md" in out
    assert "c.txt" not in out

    rc, out, _ = run(mod, capsys, root, "--ext", "md", "--format", "json")
    assert rc == 0
    data = json.loads(out)
    assert [e["path"] for e in data["entries"] if e["type"] == "file"] == ["A.MD", "sub/d.Md"]
    assert data["summary"]["files"] == 2
    assert data["summary"]["by_ext"] == {".md": {"files": 2, "bytes": 5}}


def test_sort_name_size_mtime(tmp_path, mod, capsys):
    root = tmp_path / "sort"
    root.mkdir()
    small = write(root, "small.txt", b"1")
    medium = write(root, "medium.txt", b"22")
    large = write(root, "large.txt", b"333")
    os.utime(small, (1_600_000_000, 1_600_000_000))
    os.utime(medium, (1_700_000_000, 1_700_000_000))
    os.utime(large, (1_650_000_000, 1_650_000_000))

    rc, out, _ = run(mod, capsys, root, "--files-only", "--no-report", "--sort", "size")
    assert rc == 0
    assert [ln.split()[1] for ln in out.splitlines()[1:]] == ["small.txt", "medium.txt", "large.txt"]

    rc, out, _ = run(mod, capsys, root, "--files-only", "--no-report", "--sort", "mtime")
    assert rc == 0
    assert [ln.split()[1] for ln in out.splitlines()[1:]] == ["small.txt", "large.txt", "medium.txt"]

    rc, out, _ = run(mod, capsys, root, "--files-only", "--no-report", "--sort", "name")
    assert rc == 0
    assert [ln.split()[1] for ln in out.splitlines()[1:]] == ["large.txt", "medium.txt", "small.txt"]


def test_top_n_summary_and_zero_byte(tmp_path, mod, capsys):
    root = tmp_path / "top"
    root.mkdir()
    write(root, "a.md", b"a" * 10)
    write(root, "b.md", b"b" * 50)
    empty = write(root, "c.md", b"")
    assert empty.stat().st_size == 0
    rc, out, _ = run(mod, capsys, root, "--format", "json", "--top", "1", "--sha256")
    assert rc == 0
    data = json.loads(out)
    assert data["summary"]["largest"] == [{"path": "b.md", "bytes": 50}]
    assert data["summary"]["total_bytes"] == 60
    sha_by_path = {e["path"]: e["sha256"] for e in data["entries"] if e["type"] == "file"}
    assert sha_by_path["c.md"] == hashlib.sha256(b"").hexdigest()

    rc, out, _ = run(mod, capsys, root, "--top", "1")
    assert rc == 0
    assert "目录数: 0" in out and "文件数: 3" in out
    assert "总字节: 60" in out
    assert "Top 1" in out
    assert "b.md" in out.split("最大文件 Top 1:")[1]


def test_empty_directory(tmp_path, mod, capsys):
    root = tmp_path / "nothing"
    root.mkdir()
    rc, out, _ = run(mod, capsys, root)
    assert rc == 0
    assert out.splitlines()[0] == "nothing/"
    assert "目录数: 0" in out and "文件数: 0" in out and "总字节: 0" in out

    rc, out, _ = run(mod, capsys, root, "--format", "json")
    assert rc == 0
    data = json.loads(out)
    assert data["entries"] == []
    assert data["summary"] == {
        "dirs": 0, "files": 0, "total_bytes": 0, "by_ext": {}, "largest": [],
    }


def test_ignore_defaults_cli_ignore_file_and_hidden(tmp_path, mod, capsys):
    root = tmp_path / "ign"
    root.mkdir()
    write(root, "keep.md", b"k")
    write(root, "drop.tmp", b"t")
    write(root, "keep.log", b"k")
    write(root, "drop.log", b"d")
    write(root, "docs/_draft/x.md", b"x")
    write(root, "sub/notes.txt", b"n")
    write(root, "_cache/child.txt", b"c")
    write(root, ".secret.md", b"s")
    write(root, ".hidden_dir/inner.md", b"i")
    write(root, ".git/config", b"g")
    write(root, "__pycache__/x.pyc", b"p")
    write(root, "pkg.egg-info/PKG-INFO", b"e")

    ignore_file = tmp_path / "rules.txt"
    ignore_file.write_text(
        "# comment\n\n*.log\n!keep.log\n_cache/\n", encoding="utf-8",
    )

    rc, out, _ = run(mod, capsys, root, "--no-report",
                     "--ignore", "*.tmp", "--ignore", "docs/_draft/*",
                     "--ignore-file", ignore_file)
    assert rc == 0
    assert "keep.md" in out and "notes.txt" in out and "keep.log" in out
    for absent in ("drop.tmp", "drop.log", "x.md", "_cache", "child.txt",
                   ".secret.md", ".hidden_dir", "inner.md", ".git", "__pycache__",
                   "pkg.egg-info", "PKG-INFO"):
        assert absent not in out, absent

    # JSON 清单同步应用忽略
    rc, out, _ = run(mod, capsys, root, "--format", "json",
                     "--ignore", "*.tmp", "--ignore-file", ignore_file)
    assert rc == 0
    paths = {e["path"] for e in json.loads(out)["entries"]}
    assert "keep.log" in paths and "keep.md" in paths and "sub/notes.txt" in paths
    assert "drop.log" not in paths and "drop.tmp" not in paths
    assert all(not p.startswith(("_cache", ".git", "__pycache__")) for p in paths)

    # --hidden 打开后可见普通隐藏文件，但默认忽略的 .git / __pycache__ 仍跳过
    rc, out, _ = run(mod, capsys, root, "--no-report", "--hidden",
                     "--ignore", "*.tmp", "--ignore-file", ignore_file)
    assert rc == 0
    assert ".secret.md" in out and ".hidden_dir/" in out and "inner.md" in out
    assert ".git" not in out and "__pycache__" not in out


def test_json_summary_entries_consistent(tmp_path, mod, capsys):
    root = tmp_path / "docs"
    root.mkdir()
    write(root, "a.md", b"hello")
    write(root, "sub/b.md", b"world!")
    write(root, "sub/c.txt", b"12345")
    rc, out, _ = run(mod, capsys, root, "--format", "json", "--sha256")
    assert rc == 0
    assert len(out.strip().splitlines()) == 1
    data = json.loads(out)
    assert data["root"] == str(root)
    entries = data["entries"]
    summary = data["summary"]
    dirs = [e for e in entries if e["type"] == "dir"]
    files = [e for e in entries if e["type"] == "file"]
    assert summary["dirs"] == len(dirs) == 1
    assert summary["files"] == len(files) == 3
    assert summary["total_bytes"] == sum(e["bytes"] for e in files) == 16
    assert summary["by_ext"] == {
        ".md": {"files": 2, "bytes": 11},
        ".txt": {"files": 1, "bytes": 5},
    }
    assert summary["largest"] == [
        {"path": "sub/b.md", "bytes": 6},
        {"path": "a.md", "bytes": 5},
        {"path": "sub/c.txt", "bytes": 5},
    ]
    file_sha = {e["path"]: e["sha256"] for e in files}
    assert file_sha["a.md"] == hashlib.sha256(b"hello").hexdigest()
    assert all(len(v) == 64 for v in file_sha.values())
    assert all(e["sha256"] is None for e in dirs)
    assert all(isinstance(e["depth"], int) and e["depth"] >= 1 for e in entries)


def test_json_sha256_null_when_disabled(tmp_path, mod, capsys):
    root = tmp_path / "nohash"
    root.mkdir()
    write(root, "a.md", b"abc")
    rc, out, _ = run(mod, capsys, root, "--format", "json")
    assert rc == 0
    data = json.loads(out)
    assert data["entries"][0]["sha256"] is None


def test_csv_format_and_csv_file(tmp_path, mod, capsys):
    root = tmp_path / "csvroot"
    root.mkdir()
    write(root, "a.md", b"abc")
    write(root, "sub/b.txt", b"hello")
    rc, out, _ = run(mod, capsys, root, "--format", "csv")
    assert rc == 0
    rows = list(csv.reader(out.splitlines()))
    assert rows[0] == ["path", "ext", "bytes", "mtime", "sha256"]
    assert len(rows) == 3
    assert rows[1][0] == "a.md" and rows[1][1] == ".md" and rows[1][2] == "3"
    assert rows[2][0] == "sub/b.txt" and rows[2][4] == ""
    assert all(len(r[3]) == 10 for r in rows[1:])

    csv_path = tmp_path / "out" / "list.csv"
    rc, out, _ = run(mod, capsys, root, "--csv", csv_path, "--no-report")
    assert rc == 0
    assert "csvroot/" in out and "a.md" in out
    csv_rows = list(csv.reader(csv_path.read_text(encoding="utf-8").splitlines()))
    assert csv_rows[0] == ["path", "ext", "bytes", "mtime", "sha256"]
    assert [r[0] for r in csv_rows[1:]] == ["a.md", "sub/b.txt"]

    csv_path_sha = tmp_path / "sha.csv"
    rc, _, _ = run(mod, capsys, root, "--csv", csv_path_sha, "--sha256", "--no-report")
    assert rc == 0
    sha_rows = list(csv.reader(csv_path_sha.read_text(encoding="utf-8").splitlines()))
    assert sha_rows[1][4] == hashlib.sha256(b"abc").hexdigest()


def test_output_file_matches_stdout(tmp_path, mod, capsys):
    root = tmp_path / "root"
    root.mkdir()
    write(root, "a.md", b"abc")
    rc, out, _ = run(mod, capsys, root)
    assert rc == 0
    out_file = tmp_path / "nested" / "tree.txt"
    rc, out2, _ = run(mod, capsys, root, "-o", out_file)
    assert rc == 0 and out2 == ""
    assert out_file.read_text(encoding="utf-8") == out

    json_file = tmp_path / "nested" / "tree.json"
    rc, out3, _ = run(mod, capsys, root, "--format", "json", "-o", json_file)
    assert rc == 0 and out3 == ""
    assert json.loads(json_file.read_text(encoding="utf-8"))["summary"]["files"] == 1


def test_unicode_space_names_and_duplicates(tmp_path, mod, capsys):
    root = tmp_path / "中文 目录😀"
    root.mkdir()
    write(root, "说明 文档.md", b"a")
    write(root, "a/同名.md", b"b")
    write(root, "b/同名.md", b"c")
    rc, out, _ = run(mod, capsys, root, "--no-report")
    assert rc == 0
    lines = out.splitlines()
    assert lines[0] == "中文 目录😀/"
    assert any("说明 文档.md" in ln for ln in lines)
    assert sum(1 for ln in lines if ln.endswith("同名.md")) == 2
    rc, out, _ = run(mod, capsys, root, "--format", "json")
    assert rc == 0
    paths = [e["path"] for e in json.loads(out)["entries"] if e["type"] == "file"]
    assert paths == ["a/同名.md", "b/同名.md", "说明 文档.md"]


def test_symlink_default_and_cycle_with_follow(tmp_path, mod, capsys):
    root = tmp_path / "links"
    root.mkdir()
    write(root, "a.md", b"a")
    sub = root / "sub"
    sub.mkdir()
    write(sub, "b.md", b"b")
    try:
        (sub / "loop").symlink_to(root, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("当前环境不支持创建符号链接")

    rc, out, err = run(mod, capsys, root, "--no-report")
    assert rc == 0
    assert out.count("a.md") == 1
    assert "loop/a.md" not in out

    rc, out, err = run(mod, capsys, root, "--follow-symlinks", "--no-report")
    assert rc == 0
    assert out.count("a.md") == 1
    assert "符号链接环" in err
    assert "Traceback" not in err


def test_single_file_read_failure_warns_and_skips(tmp_path, mod, capsys, monkeypatch):
    root = tmp_path / "perm"
    root.mkdir()
    write(root, "good.bin", b"good")
    write(root, "bad.bin", b"bad")
    real_open = builtins.open

    def fake_open(file, mode="r", *args, **kwargs):
        if str(file).endswith("bad.bin") and "b" in mode:
            raise PermissionError("denied")
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fake_open)
    rc, out, err = run(mod, capsys, root, "--format", "json", "--sha256")
    assert rc == 0
    data = json.loads(out)
    paths = [e["path"] for e in data["entries"]]
    assert "good.bin" in paths and "bad.bin" not in paths
    assert "无法读取文件" in err and "bad.bin" in err


def test_restricted_subdirectory_warns(tmp_path, mod, capsys, monkeypatch):
    root = tmp_path / "lockroot"
    root.mkdir()
    write(root, "ok.md", b"ok")
    locked = root / "locked"
    locked.mkdir()
    write(locked, "secret.md", b"secret")
    real_scandir = mod.os.scandir

    def fake_scandir(path):
        if Path(path).name == "locked":
            raise PermissionError("denied")
        return real_scandir(path)

    monkeypatch.setattr(mod.os, "scandir", fake_scandir)
    rc, out, err = run(mod, capsys, root, "--no-report")
    assert rc == 0
    assert "ok.md" in out
    assert "secret.md" not in out
    assert "无法读取目录" in err


def test_error_cases_clean_chinese_and_no_partial_output(tmp_path, mod, capsys):
    root = tmp_path / "root"
    root.mkdir()
    write(root, "a.md", b"a")
    a_file = root / "a.md"

    cases = [
        ([str(tmp_path / "missing")], "目录不存在"),
        ([str(a_file)], "不是目录"),
        ([str(root), "--ignore-file", str(tmp_path / "no-rules")], "忽略规则文件不存在"),
        ([str(root), "--depth", "-1"], "--depth"),
        ([str(root), "--top", "-2"], "--top"),
        ([str(root), "--dirs-only", "--files-only"], "--dirs-only"),
    ]
    for idx, (args, needle) in enumerate(cases):
        out_file = tmp_path / ("out_%d.txt" % idx)
        csv_file = tmp_path / ("csv_%d.csv" % idx)
        rc, out, err = run(mod, capsys, *args, "-o", out_file, "--csv", csv_file)
        assert rc == 1, args
        assert needle in err, err
        assert "Traceback" not in err
        assert not out_file.exists() and not csv_file.exists()
        assert out == ""

    bad_ignore = tmp_path / "bad-rules.txt"
    bad_ignore.write_bytes(b"\xff\xfe\x00broken")
    out_file = tmp_path / "bad_out.txt"
    rc, _, err = run(mod, capsys, root, "--ignore-file", bad_ignore, "-o", out_file)
    assert rc == 1 and "UTF-8" in err and not out_file.exists()

    with pytest.raises(SystemExit) as exc:
        mod.main([str(root), "--sort", "bogus"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        mod.main([str(root), "--format", "xml"])
    assert exc.value.code == 2


def test_source_directory_never_modified(tmp_path, mod, capsys):
    root = tmp_path / "readonly-src"
    root.mkdir()
    a = write(root, "a.md", b"keep this bytes")
    b = write(root, "sub/b.txt", b"\x00\x01\x02")
    before = {a: a.read_bytes(), b: b.read_bytes()}
    rc, out, _ = run(mod, capsys, root, "--format", "json", "--sha256")
    assert rc == 0
    assert json.loads(out)["summary"]["files"] == 2
    assert a.read_bytes() == before[a]
    assert b.read_bytes() == before[b]
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()) == [
        "a.md", "sub/b.txt",
    ]
