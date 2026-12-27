"""pipeline --jobs / --fail-fast：并发结果与单线程一致，失败项线程安全收集。"""
import json
import sys
import threading
import time
from pathlib import Path

from conftest import load_script


def _make_inputs(folder):
    folder.mkdir()
    (folder / "a.txt").write_text("# 标题 A\n\n正文 A。\n", encoding="utf-8")
    (folder / "bad.txt").write_text("没有标题的一段正文。\n", encoding="utf-8")
    (folder / "c.txt").write_text("# 标题 C\n\n正文 C。\n", encoding="utf-8")


def _run(argv_args):
    mod = load_script("pipeline")
    old_argv = sys.argv
    sys.argv = ["pipeline", *map(str, argv_args)]
    try:
        return mod.main()
    finally:
        sys.argv = old_argv


def _details(out):
    lines = (out / "pipeline_report.txt").read_text(encoding="utf-8").splitlines()
    return lines[lines.index("详细清单:") + 1:]


def _instrumented(orig, lock, state):
    def wrapped(script_name, *args):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        try:
            time.sleep(0.05)
            return orig(script_name, *args)
        finally:
            with lock:
                state["active"] -= 1
    return wrapped


def test_jobs_2_matches_jobs_1(tmp_path):
    src1, out1 = tmp_path / "in1", tmp_path / "out1"
    _make_inputs(src1)
    mod1 = load_script("pipeline")
    lock1, state1 = threading.Lock(), {"active": 0, "peak": 0}
    mod1.run_py = _instrumented(mod1.run_py, lock1, state1)
    old_argv = sys.argv
    sys.argv = ["pipeline", str(src1), "--out", str(out1), "--jobs", "1"]
    try:
        rc1 = mod1.main()
    finally:
        sys.argv = old_argv

    src2, out2 = tmp_path / "in2", tmp_path / "out2"
    _make_inputs(src2)
    mod2 = load_script("pipeline")
    lock2, state2 = threading.Lock(), {"active": 0, "peak": 0}
    mod2.run_py = _instrumented(mod2.run_py, lock2, state2)
    sys.argv = ["pipeline", str(src2), "--out", str(out2), "--jobs", "2"]
    try:
        rc2 = mod2.main()
    finally:
        sys.argv = old_argv

    assert rc1 == 1 and rc2 == 1
    assert state1["peak"] == 1
    assert state2["peak"] >= 2                    # --jobs 2 真的并发执行
    assert _details(out1) == _details(out2)       # 失败项收集与报告顺序一致
    assert out1.joinpath("a.md").read_text(encoding="utf-8") == out2.joinpath("a.md").read_text(encoding="utf-8")
    assert out1.joinpath("c.md").read_text(encoding="utf-8") == out2.joinpath("c.md").read_text(encoding="utf-8")


def test_jobs_2_json_outputs_keep_file_order(tmp_path, capsys):
    src = tmp_path / "in"
    src.mkdir()
    for name in ("z.txt", "a.txt", "m.txt"):
        (src / name).write_text(f"# {name}\n\n正文 {name}。\n", encoding="utf-8")
    out = tmp_path / "out"
    rc = _run([src, "--out", out, "--jobs", "2", "--json"])
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert [Path(p).name for p in payload["outputs"]] == ["a.md", "m.md", "z.md"]
    assert payload["stats"]["lint_passed"] == 3


def test_fail_fast_stops_after_first_failure(tmp_path):
    src = tmp_path / "in"
    src.mkdir()
    (src / "a_bad.txt").write_text("没有标题的一段正文。\n", encoding="utf-8")
    (src / "b_ok.txt").write_text("# 标题 B\n\n正文 B。\n", encoding="utf-8")
    out = tmp_path / "out"
    rc = _run([src, "--out", out, "--fail-fast"])
    assert rc == 1
    assert not (out / "b_ok.md").exists()        # 遇失败后不再处理后续文件


def test_jobs_zero_is_rejected(tmp_path):
    import pytest

    src = tmp_path / "in"
    src.mkdir()
    with pytest.raises(SystemExit) as ei:
        _run([src, "--jobs", "0"])
    assert ei.value.code == 2
