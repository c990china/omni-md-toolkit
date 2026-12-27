"""batch_md：批量转换清单、sha256 断点续跑、失败隔离与并发。"""
import json
import sys

from conftest import load_script

GOOD_MD = "# 标题\n\n一段正文。\n"
GOOD_TXT = "# 笔记\n\n第一条笔记。\n"


def _run_batch(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["batch_md", *map(str, args)])
    return load_script("batch_md").main()


def _read_manifest(out):
    lines = (out / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _by_source(out):
    return {rec["source"]: rec for rec in _read_manifest(out)}


def test_first_run_all_ok_second_run_all_skipped(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    (src / "a.md").write_text(GOOD_MD, encoding="utf-8")
    (src / "b.txt").write_text(GOOD_TXT, encoding="utf-8")
    out = tmp_path / "out"

    assert _run_batch(monkeypatch, src, "--out", out) == 0
    recs = _read_manifest(out)
    assert len(recs) == 2
    assert {r["status"] for r in recs} == {"ok"}
    for r in recs:
        assert r["sha256"] and r["out"] and r["bytes"] > 0
        assert r["error"] == "" and r["ts"]

    capsys.readouterr()
    assert _run_batch(monkeypatch, src, "--out", out) == 0
    recs = _read_manifest(out)
    assert len(recs) == 2
    assert {r["status"] for r in recs} == {"skipped"}
    assert len(recs) == 2
    assert "skipped" in capsys.readouterr().out


def test_changed_content_is_reprocessed(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    f = src / "a.txt"
    f.write_text(GOOD_TXT, encoding="utf-8")
    out = tmp_path / "out"

    assert _run_batch(monkeypatch, src, "--out", out) == 0
    old = _by_source(out)[str(f.resolve())]
    old_sha = old["sha256"]
    capsys.readouterr()

    f.write_text("# 笔记\n\n内容已经修改。\n", encoding="utf-8")
    assert _run_batch(monkeypatch, src, "--out", out) == 0
    new = _by_source(out)[str(f.resolve())]
    assert new["status"] == "ok"
    assert new["sha256"] != old_sha
    assert "已经修改" in (out / "a.md").read_text(encoding="utf-8")
    assert "[ok]" in capsys.readouterr().out


def test_deleting_source_keeps_old_manifest_record(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    keep = src / "keep.md"
    gone = src / "gone.md"
    keep.write_text(GOOD_MD, encoding="utf-8")
    gone.write_text("# 将删除\n\n正文。\n", encoding="utf-8")
    out = tmp_path / "out"

    assert _run_batch(monkeypatch, src, "--out", out) == 0
    assert len(_read_manifest(out)) == 2
    capsys.readouterr()

    gone.unlink()
    assert _run_batch(monkeypatch, src, "--out", out) == 0
    recs = _by_source(out)
    assert len(recs) == 2
    assert str(gone.resolve()) in recs
    assert recs[str(keep.resolve())]["status"] == "skipped"


def test_failure_is_isolated_and_recorded(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    good = src / "good.txt"
    bad = src / "bad.txt"
    good.write_text(GOOD_TXT, encoding="utf-8")
    bad.write_text("没有任何标题的一段正文，会被判为缺少 H1。\n", encoding="utf-8")
    out = tmp_path / "out"

    assert _run_batch(monkeypatch, src, "--out", out) == 1
    recs = _by_source(out)
    assert recs[str(good.resolve())]["status"] == "ok"
    assert recs[str(bad.resolve())]["status"] == "failed"
    assert recs[str(bad.resolve())]["error"]
    err = capsys.readouterr().err
    assert "[失败]" in err and "bad.txt" in err


def test_retry_failed_only_reruns_failed(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    bad = src / "bad.txt"
    good = src / "good.txt"
    bad.write_text("没有任何标题的一段正文。\n", encoding="utf-8")
    good.write_text(GOOD_TXT, encoding="utf-8")
    out = tmp_path / "out"

    assert _run_batch(monkeypatch, src, "--out", out) == 1
    capsys.readouterr()

    bad.write_text(GOOD_TXT, encoding="utf-8")
    assert _run_batch(monkeypatch, src, "--out", out, "--retry-failed") == 0
    recs = _by_source(out)
    assert recs[str(bad.resolve())]["status"] == "ok"
    assert recs[str(good.resolve())]["status"] == "skipped"


def test_jobs_two_produces_correct_results(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    for i, name in enumerate(["甲", "乙", "丙", "丁"]):
        (src / f"doc{i}.txt").write_text(
            "# 文档%s\n\n第%d份正文。\n" % (name, i), encoding="utf-8")
    out = tmp_path / "out"

    assert _run_batch(monkeypatch, src, "--out", out, "--jobs", "2") == 0
    recs = _by_source(out)
    assert len(recs) == 4
    assert {r["status"] for r in recs.values()} == {"ok"}
    for i in range(4):
        assert (out / f"doc{i}.md").is_file()
        assert "正文" in (out / f"doc{i}.md").read_text(encoding="utf-8")


def test_dry_run_does_not_write_manifest_or_outputs(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    (src / "a.txt").write_text(GOOD_TXT, encoding="utf-8")
    out = tmp_path / "out"

    assert _run_batch(monkeypatch, src, "--out", out, "--dry-run") == 0
    assert not out.exists()
    text = capsys.readouterr().out
    assert "a.txt" in text


def test_ext_filter_and_json_summary(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    (src / "a.txt").write_text(GOOD_TXT, encoding="utf-8")
    (src / "b.md").write_text(GOOD_MD, encoding="utf-8")
    out = tmp_path / "out"

    assert _run_batch(monkeypatch, src, "--out", out, "--ext", ".txt", "--json") == 0
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload == {"processed": 1, "skipped": 0, "failed": 0, "total": 1}
    assert len(_read_manifest(out)) == 1
    assert (out / "a.md").is_file() and not (out / "b.md").exists()
