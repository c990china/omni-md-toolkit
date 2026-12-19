"""pipeline：目录级批量流水线（它用 subprocess 调各脚本，是「安装后仍能互相找到」的关键路径）。"""
import sys

from conftest import DOCX_PARAS, DOCX_TITLE, load_script, make_docx


def _run_pipeline(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["pipeline", *map(str, args)])
    return load_script("pipeline").main()


def test_pipeline_converts_folder_and_writes_report(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    make_docx(src / "报告.docx")
    (src / "notes.txt").write_text("# 笔记\n\n第一条笔记。\n", encoding="utf-8")
    out = tmp_path / "out"

    rc = _run_pipeline(monkeypatch, src, "--out", out)
    assert rc == 0
    report = (out / "pipeline_report.txt").read_text(encoding="utf-8")
    assert "[PASS] 报告.docx" in report and "[PASS] notes.txt" in report
    md = (out / "报告.md").read_text(encoding="utf-8")
    assert f"# {DOCX_TITLE}" in md and DOCX_PARAS[0] in md                # 产物已经过自整理


def test_pipeline_fails_loudly_when_gate_finds_errors(tmp_path, monkeypatch, capsys):
    """门禁有 E 级问题时流水线必须以非 0 退出，不能报「完成」了事。"""
    src = tmp_path / "in"
    src.mkdir()
    (src / "bad.txt").write_text("没有任何标题的一段正文，会被判为缺少 H1。\n", encoding="utf-8")
    out = tmp_path / "out"

    rc = _run_pipeline(monkeypatch, src, "--out", out)
    report = (out / "pipeline_report.txt").read_text(encoding="utf-8")
    assert "[FAIL] bad.txt" in report
    assert rc == 1


def test_pipeline_skip_exists_does_not_touch_finished_outputs(tmp_path, monkeypatch, capsys):
    src = tmp_path / "in"
    src.mkdir()
    make_docx(src / "报告.docx")
    out = tmp_path / "out"

    assert _run_pipeline(monkeypatch, src, "--out", out) == 0
    md_path = out / "报告.md"
    before = (md_path.read_bytes(), md_path.stat().st_mtime_ns)

    assert _run_pipeline(monkeypatch, src, "--out", out, "--skip-exists") == 0
    assert (md_path.read_bytes(), md_path.stat().st_mtime_ns) == before        # 断点续跑：已有产物不重写
    report = (out / "pipeline_report.txt").read_text(encoding="utf-8")
    assert "跳过: 1" in report


def test_pipeline_rejects_missing_folder(tmp_path, monkeypatch):
    import pytest

    monkeypatch.setattr(sys, "argv", ["pipeline", str(tmp_path / "nope")])
    with pytest.raises(SystemExit) as ei:
        load_script("pipeline").main()
    assert ei.value.code == 1
