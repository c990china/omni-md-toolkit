"""convert / pipeline --json：stdout 仅一行可解析 JSON，人类日志走 stderr。"""
import json
import sys

from conftest import load_script


def _one_json_line(text):
    lines = [line for line in text.splitlines() if line.strip()]
    assert len(lines) == 1, f"stdout 应只有一行 JSON，实际 {len(lines)} 行: {text!r}"
    return json.loads(lines[0])


def test_convert_json_success(tmp_path, monkeypatch, capsys):
    src = tmp_path / "notes.txt"
    src.write_text("# 标题\n\n正文内容。\n", encoding="utf-8")
    out_md = tmp_path / "out" / "notes.md"
    mod = load_script("convert")
    monkeypatch.setattr(sys, "argv", ["convert", str(src), "-o", str(out_md), "--json"])

    rc = mod.main()
    captured = capsys.readouterr()
    assert rc == 0
    payload = _one_json_line(captured.out)
    assert payload["input"] == str(src)
    assert payload["output"] == str(out_md)
    assert payload["exit_code"] == 0
    assert payload["status"] == "success"
    assert payload["duration_seconds"] >= 0
    assert payload["gate"]["ran"] is True
    assert payload["gate"]["passed"] is True
    assert payload["error"] is None
    assert captured.err.strip()                    # 人类可读日志仍在 stderr
    assert out_md.is_file()


def test_convert_json_failure_still_one_line(tmp_path, monkeypatch, capsys):
    src = tmp_path / "bad.xyz"
    src.write_text("x", encoding="utf-8")
    mod = load_script("convert")
    monkeypatch.setattr(sys, "argv", ["convert", str(src), "--json"])

    rc = mod.main()
    captured = capsys.readouterr()
    assert rc == 2
    payload = _one_json_line(captured.out)
    assert payload["exit_code"] == 2
    assert payload["status"] == "error"
    assert payload["error"]


def test_pipeline_json_success(tmp_path, monkeypatch, capsys):
    src_dir = tmp_path / "in"
    src_dir.mkdir()
    (src_dir / "a.txt").write_text("# 标题 A\n\n正文 A。\n", encoding="utf-8")
    (src_dir / "b.txt").write_text("# 标题 B\n\n正文 B。\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    mod = load_script("pipeline")
    monkeypatch.setattr(sys, "argv", ["pipeline", str(src_dir), "--out", str(out_dir), "--json"])

    rc = mod.main()
    captured = capsys.readouterr()
    assert rc == 0
    payload = _one_json_line(captured.out)
    assert payload["input"] == str(src_dir.resolve())
    assert payload["exit_code"] == 0
    assert payload["status"] == "success"
    assert payload["duration_seconds"] >= 0
    assert payload["gate_passed"] is True
    assert payload["errors"] == []
    assert payload["outputs"] == [str(out_dir / "a.md"), str(out_dir / "b.md")]
    assert all((out_dir / name).is_file() for name in ("a.md", "b.md", "pipeline_report.txt"))
    assert captured.err.strip()


def test_pipeline_json_reports_errors(tmp_path, monkeypatch, capsys):
    src_dir = tmp_path / "in"
    src_dir.mkdir()
    (src_dir / "bad.txt").write_text("没有任何标题的一段正文。\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    mod = load_script("pipeline")
    monkeypatch.setattr(sys, "argv", ["pipeline", str(src_dir), "--out", str(out_dir), "--json"])

    rc = mod.main()
    captured = capsys.readouterr()
    assert rc == 1
    payload = _one_json_line(captured.out)
    assert payload["exit_code"] == 1
    assert payload["status"] == "failed"
    assert payload["gate_passed"] is False
    assert any("bad.txt" in e for e in payload["errors"])
