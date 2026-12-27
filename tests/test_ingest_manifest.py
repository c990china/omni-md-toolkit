"""增量摄取清单 ingest_manifest：差异比对、apply/dry-run、损坏重建、回调与分块。"""
import json
import sys
from pathlib import Path

from conftest import load_script


def _mod():
    return load_script("ingest_manifest")


def _run(mod, capsys, *args):
    rc = mod.main(list(args))
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _write_corpus(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / "a.md").write_text("# A\n\nAlpha.\n", encoding="utf-8")
    (root / "b.md").write_text("# B\n\nBeta.\n", encoding="utf-8")
    return root


def test_first_run_all_added_and_dry_run_does_not_write(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    manifest = tmp_path / ".ingest.json"
    rc, out, err = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest))
    assert rc == 0
    assert "新增 2 / 变更 0 / 未变 0 / 删除 0" in out
    assert "[新增] a.md" in out and "[新增] b.md" in out
    assert not manifest.exists()


def test_apply_writes_manifest_with_hash_metadata(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    manifest = tmp_path / ".ingest.json"
    rc, out, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest), "--apply")
    assert rc == 0
    assert manifest.is_file()
    data = json.loads(manifest.read_text(encoding="utf-8"))
    files = data["files"]
    assert set(files) == {"a.md", "b.md"}
    for meta in files.values():
        assert len(meta["sha256"]) == 64
        assert meta["size"] > 0
        assert isinstance(meta["mtime"], float)


def test_change_add_remove_are_classified(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    manifest = tmp_path / ".ingest.json"
    assert _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest), "--apply")[0] == 0

    (corpus / "a.md").write_text("# A\n\nAlpha changed.\n", encoding="utf-8")
    (corpus / "c.md").write_text("# C\n\nGamma.\n", encoding="utf-8")
    (corpus / "b.md").unlink()

    rc, out, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest))
    assert rc == 0
    assert "新增 1 / 变更 1 / 未变 0 / 删除 1" in out
    assert "[新增] c.md" in out
    assert "[变更] a.md" in out
    assert "[删除] b.md" in out

    rc, out, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest), "--apply")
    files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    assert set(files) == {"a.md", "c.md"}


def test_unchanged_files_are_counted(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    manifest = tmp_path / ".ingest.json"
    _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest), "--apply")
    (corpus / "a.md").write_text("# A\n\nAlpha changed.\n", encoding="utf-8")
    rc, out, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest))
    assert rc == 0
    assert "新增 0 / 变更 1 / 未变 1 / 删除 0" in out


def test_recursive_scan_includes_nested_markdown(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    nested = corpus / "sub"
    nested.mkdir()
    (nested / "deep.md").write_text("# Deep\n\nNested.\n", encoding="utf-8")
    manifest = tmp_path / ".ingest.json"

    rc, out, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest))
    assert rc == 0 and "新增 2" in out and "deep.md" not in out

    rc, out, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest), "-r")
    assert rc == 0 and "新增 3" in out and "[新增] sub/deep.md" in out


def test_corrupt_manifest_warns_and_rebuilds(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    manifest = tmp_path / ".ingest.json"
    manifest.write_text("{not valid json", encoding="utf-8")

    rc, out, err = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest))
    assert rc == 0
    assert "损坏" in err
    assert "新增 2" in out
    assert manifest.read_text(encoding="utf-8") == "{not valid json"   # dry-run 不覆盖

    rc, _, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest), "--apply")
    assert rc == 0
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert set(data["files"]) == {"a.md", "b.md"}


def test_missing_dir_errors_cleanly(tmp_path, capsys):
    mod = _mod()
    rc, out, err = _run(mod, capsys, "--dir", str(tmp_path / "missing"))
    assert rc == 2
    assert "目录不存在" in err
    assert out == ""


def test_json_output_is_structured(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    manifest = tmp_path / ".ingest.json"
    rc, out, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest), "--json")
    assert rc == 0
    payload = json.loads(out)
    assert payload["mode"] == "dry-run"
    assert payload["summary"] == {"added": 2, "changed": 0, "unchanged": 0, "removed": 0}
    assert payload["added"] == ["a.md", "b.md"]
    assert payload["removed"] == []


def test_chunk_apply_only_emits_changed_files_preserving_structure(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    sub = corpus / "sub"
    sub.mkdir()
    (sub / "doc.md").write_text("# Doc\n\n## One\n\nBody one.\n\n## Two\n\nBody two.\n", encoding="utf-8")
    manifest = tmp_path / ".ingest.json"
    out_dir = tmp_path / "out"

    rc, _, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest),
                    "--apply", "--chunk", "--out", str(out_dir), "-r")
    assert rc == 0
    chunk_file = out_dir / "sub" / "doc.chunks.jsonl"
    assert chunk_file.is_file()
    rows = [json.loads(line) for line in chunk_file.read_text(encoding="utf-8").splitlines() if line]
    assert [r["heading_path"] for r in rows] == [["Doc", "One"], ["Doc", "Two"]]
    assert all(r["source"] == "sub/doc.md" for r in rows)

    # 第二次无变更：不再重写
    chunk_file.unlink()
    rc, _, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest),
                    "--apply", "--chunk", "--out", str(out_dir), "-r")
    assert rc == 0
    assert not chunk_file.exists()


def test_cmd_callback_runs_with_file_placeholder(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    manifest = tmp_path / ".ingest.json"
    helper = tmp_path / "record.py"
    log_file = tmp_path / "seen.txt"
    helper.write_text(
        "import sys\n"
        f"with open({str(log_file)!r}, 'a', encoding='utf-8') as fh:\n"
        "    fh.write(sys.argv[1] + '\\n')\n",
        encoding="utf-8",
    )
    cmd = f'"{sys.executable}" "{helper}" "{{file}}"'
    rc, _, _ = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest),
                    "--apply", "--cmd", cmd)
    assert rc == 0
    seen = log_file.read_text(encoding="utf-8").splitlines()
    assert len(seen) == 2
    assert {Path(p).name for p in seen} == {"a.md", "b.md"}


def test_cmd_without_placeholder_fails(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    manifest = tmp_path / ".ingest.json"
    rc, _, err = _run(mod, capsys, "--dir", str(corpus), "--manifest", str(manifest),
                      "--apply", "--cmd", f'"{sys.executable}" -c "pass"')
    assert rc == 1
    assert "占位符" in err


def test_chunk_requires_out(tmp_path, capsys):
    mod = _mod()
    corpus = _write_corpus(tmp_path / "corpus")
    rc, _, err = _run(mod, capsys, "--dir", str(corpus), "--apply", "--chunk")
    assert rc == 2
    assert "--out" in err
