"""watch_md：目录监听增量转换（using tmp_path 合成文件，不依赖真实 docx）。"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WATCH_SCRIPT = REPO_ROOT / "scripts" / "watch_md.py"
MANIFEST = ".omni-watch-manifest.json"


def run_watch(*args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    env["PYTHONIOENCODING"] = "utf-8"
    r = subprocess.run(
        [sys.executable, str(WATCH_SCRIPT), *args],
        capture_output=True, env=env, check=False)
    r.out = r.stdout.decode("utf-8", "replace")
    r.err = r.stderr.decode("utf-8", "replace")
    return r


def load_report(r):
    return json.loads(r.out)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def test_once_end_to_end_add_change_skip_delete(tmp_path):
    src = tmp_path / "in"
    out = tmp_path / "out"
    (src / "sub").mkdir(parents=True)
    a = src / "a.md"
    a.write_bytes(b"\xef\xbb\xbf# Title\r\n\r\nHello\r\n")
    b = src / "sub" / "b.md"
    b.write_text("# B\n", encoding="utf-8")

    r1 = run_watch("--in", str(src), "--out", str(out), "--once", "--json")
    assert r1.returncode == 0, r1.err
    rep1 = load_report(r1)
    assert rep1["added"] == ["a.md", "sub/b.md"]
    assert rep1["changed"] == [] and rep1["removed"] == []
    assert rep1["skipped"] == [] and rep1["errors"] == []
    # .md 直接复制并规范化：去 BOM、CRLF → LF、保留单一尾部换行
    assert (out / "a.md").read_bytes() == b"# Title\n\nHello\n"
    assert (out / "sub" / "b.md").read_text(encoding="utf-8") == "# B\n"

    manifest = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    assert manifest["version"] == 1
    assert manifest["files"]["a.md"]["sha256"] == sha256_bytes(a.read_bytes())
    assert manifest["files"]["a.md"]["out"] == "a.md"
    assert manifest["files"]["sub/b.md"]["sha256"] == sha256_bytes(b.read_bytes())
    assert manifest["files"]["sub/b.md"]["out"] == "sub/b.md"

    r2 = run_watch("--in", str(src), "--out", str(out), "--once", "--json")
    assert r2.returncode == 0, r2.err
    rep2 = load_report(r2)
    assert rep2["skipped"] == ["a.md", "sub/b.md"]
    assert rep2["added"] == [] and rep2["changed"] == []
    assert rep2["removed"] == [] and rep2["errors"] == []

    a.write_text("# Title changed\n\nBody\n", encoding="utf-8")
    r3 = run_watch("--in", str(src), "--out", str(out), "--once", "--json")
    assert r3.returncode == 0, r3.err
    rep3 = load_report(r3)
    assert rep3["changed"] == ["a.md"]
    assert rep3["skipped"] == ["sub/b.md"]
    assert rep3["added"] == [] and rep3["removed"] == []
    assert (out / "a.md").read_text(encoding="utf-8") == "# Title changed\n\nBody\n"

    b.unlink()
    r4 = run_watch("--in", str(src), "--out", str(out), "--once", "--json")
    assert r4.returncode == 0, r4.err
    rep4 = load_report(r4)
    assert rep4["removed"] == ["sub/b.md"]
    assert rep4["skipped"] == ["a.md"]
    assert rep4["added"] == [] and rep4["changed"] == [] and rep4["errors"] == []
    assert not (out / "sub" / "b.md").exists()
    manifest2 = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    assert "sub/b.md" not in manifest2["files"]
    assert "a.md" in manifest2["files"]


def test_keep_deleted_preserves_output_but_drops_manifest_entry(tmp_path):
    src = tmp_path / "in"
    out = tmp_path / "out"
    src.mkdir()
    a = src / "a.md"
    a.write_text("# A\n", encoding="utf-8")
    assert run_watch("--in", str(src), "--out", str(out), "--once").returncode == 0
    a.unlink()

    r = run_watch("--in", str(src), "--out", str(out), "--once", "--json", "--keep-deleted")
    assert r.returncode == 0, r.err
    assert load_report(r)["removed"] == ["a.md"]
    assert (out / "a.md").is_file()
    manifest = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    assert "a.md" not in manifest["files"]

    r2 = run_watch("--in", str(src), "--out", str(out), "--once", "--json", "--keep-deleted")
    assert r2.returncode == 0
    assert load_report(r2)["removed"] == []
    assert (out / "a.md").is_file()


def test_dry_run_reports_without_writing_anything(tmp_path):
    src = tmp_path / "in"
    out = tmp_path / "out"
    src.mkdir()
    (src / "a.md").write_text("# A\n", encoding="utf-8")
    (src / "b.md").write_text("# B\n", encoding="utf-8")

    r_first = run_watch("--in", str(src), "--out", str(out), "--once", "--json")
    assert r_first.returncode == 0, r_first.err

    fresh_out = tmp_path / "fresh_out"
    fresh_src = tmp_path / "fresh_in"
    fresh_src.mkdir()
    (fresh_src / "x.md").write_text("# X\n", encoding="utf-8")
    r_new = run_watch("--in", str(fresh_src), "--out", str(fresh_out),
                      "--once", "--json", "--dry-run")
    assert r_new.returncode == 0, r_new.err
    assert load_report(r_new)["added"] == ["x.md"]
    assert not fresh_out.exists()

    (src / "a.md").write_text("# A changed\n", encoding="utf-8")
    (src / "b.md").unlink()
    (src / "c.md").write_text("# C\n", encoding="utf-8")
    manifest_before = (out / MANIFEST).read_bytes()
    a_before = (out / "a.md").read_bytes()
    assert (out / "b.md").is_file()

    r_dry = run_watch("--in", str(src), "--out", str(out), "--once", "--json", "--dry-run")
    assert r_dry.returncode == 0, r_dry.err
    rep = load_report(r_dry)
    assert rep["added"] == ["c.md"]
    assert rep["changed"] == ["a.md"]
    assert rep["removed"] == ["b.md"]
    assert rep["skipped"] == []
    assert rep["errors"] == []
    assert (out / MANIFEST).read_bytes() == manifest_before
    assert (out / "a.md").read_bytes() == a_before
    assert (out / "b.md").is_file()
    assert not (out / "c.md").exists()


def test_error_isolation_keeps_other_files_and_retries(tmp_path):
    src = tmp_path / "in"
    out = tmp_path / "out"
    src.mkdir()
    bad = src / "bad.docx"
    bad.write_bytes(b"this is not a real docx")
    good = src / "good.md"
    good.write_text("# Good\n", encoding="utf-8")

    r = run_watch("--in", str(src), "--out", str(out), "--once", "--json")
    assert r.returncode == 1
    rep = load_report(r)
    assert rep["added"] == ["bad.docx", "good.md"]
    assert len(rep["errors"]) == 1
    assert rep["errors"][0]["path"] == "bad.docx"
    assert isinstance(rep["errors"][0]["error"], str) and rep["errors"][0]["error"]
    assert (out / "good.md").read_text(encoding="utf-8") == "# Good\n"
    manifest = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    assert sorted(manifest["files"]) == ["good.md"]

    # 失败文件无清单条目，下一轮自动重试；成功文件跳过
    r2 = run_watch("--in", str(src), "--out", str(out), "--once", "--json")
    assert r2.returncode == 1
    rep2 = load_report(r2)
    assert rep2["skipped"] == ["good.md"]
    assert rep2["added"] == ["bad.docx"]
    assert len(rep2["errors"]) == 1


def test_only_filter_and_json_shape_and_summary(tmp_path):
    src = tmp_path / "in"
    out = tmp_path / "out"
    src.mkdir()
    (src / "a.md").write_text("# A\n", encoding="utf-8")
    (src / "b.docx").write_bytes(b"ignored by filter")
    (src / "c.txt").write_text("ignored\n", encoding="utf-8")

    r = run_watch("--in", str(src), "--out", str(out), "--once",
                  "--only", ".md", "--json")
    assert r.returncode == 0, r.err
    rep = load_report(r)
    assert set(rep) == {"added", "changed", "removed", "skipped", "errors"}
    assert rep["added"] == ["a.md"]
    assert not (out / "b.md").exists() and not (out / "c.md").exists()
    manifest = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    assert sorted(manifest["files"]) == ["a.md"]

    out2 = tmp_path / "out2"
    r_summary = run_watch("--in", str(src), "--out", str(out2), "--once", "--only", "md")
    assert r_summary.returncode == 0, r_summary.err
    assert r_summary.out.strip().startswith("[watch]")
    assert "新增 1" in r_summary.out


def test_bad_inputs_fail_cleanly(tmp_path):
    missing = tmp_path / "no_such_dir"
    out = tmp_path / "out"
    r = run_watch("--in", str(missing), "--out", str(out), "--once")
    assert r.returncode == 2
    assert "源目录不存在" in r.err

    src = tmp_path / "in"
    src.mkdir()
    out_file = tmp_path / "out_file"
    out_file.write_text("i am a file", encoding="utf-8")
    r2 = run_watch("--in", str(src), "--out", str(out_file), "--once")
    assert r2.returncode == 2
    assert "不是目录" in r2.err

    r3 = run_watch("--in", str(src), "--out", str(out), "--once", "--only", " , ")
    assert r3.returncode == 2
    assert "--only 不能为空" in r3.err


def test_out_inside_in_is_not_scanned_as_source(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "a.md").write_text("# A\n", encoding="utf-8")
    out = root / "out"
    assert run_watch("--in", str(root), "--out", str(out), "--once", "--json").returncode == 0
    r = run_watch("--in", str(root), "--out", str(out), "--once", "--json")
    assert r.returncode == 0, r.err
    rep = load_report(r)
    assert rep["skipped"] == ["a.md"]
    assert rep["added"] == [] and rep["removed"] == []
