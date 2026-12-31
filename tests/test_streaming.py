"""流式转换（convert --stream）：大文件内存有界、增量解码、截断与进度边界。"""
import json
import subprocess
import sys

import pytest

from conftest import SCRIPTS, load_script

MB = 1024 * 1024
LARGE_TARGET = 5 * MB


def _large_raw():
    unit = ("第一段：中文内容与标点，测试增量解码。\r\n"
            "Second line with ASCII and 一些中文 mixed.\n"
            "\n")
    reps = LARGE_TARGET // len(unit.encode("utf-8")) + 1
    return b"\xef\xbb\xbf" + (unit * reps).encode("utf-8")


def _whole_file_reference(raw):
    text = raw.decode("utf-8", errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.encode("utf-8")


def _run_stream(tmp_path, src_name, raw, *args, **kwargs):
    src = tmp_path / src_name
    src.write_bytes(raw)
    out = tmp_path / (src.stem + "_stream.md")
    mod = load_script("convert")
    rc = mod.run(str(src), str(out), *args, stream=True, **kwargs)
    return rc, src, out


@pytest.mark.parametrize("ext", [".md", ".txt"])
def test_stream_output_matches_whole_file_decoding(tmp_path, capsys, ext):
    raw = _large_raw()
    rc, _, out = _run_stream(tmp_path, "big" + ext, raw, chunk_size=64 * 1024)
    captured = capsys.readouterr()

    assert rc == 0
    assert out.read_bytes() == _whole_file_reference(raw)
    assert b"\r\n" in out.read_bytes()
    assert not out.read_bytes().startswith(b"\xef\xbb\xbf")
    text = out.read_text(encoding="utf-8")
    assert "第一段" in text and "\ufffd" not in text
    assert "已跳过自整理/门禁" in captured.err
    assert captured.out == ""


def test_stream_incremental_decode_preserves_chinese_and_strips_bom_once(tmp_path, capsys):
    raw = b"\xef\xbb\xbf\xef\xbb\xbf" + "中文边界：𠮷野家\r\n第二行\n".encode("utf-8") * 8
    rc, _, out = _run_stream(tmp_path, "边界.txt", raw, chunk_size=1, do_clean=True, do_gate=True)
    captured = capsys.readouterr()

    assert rc == 0
    assert out.read_bytes() == _whole_file_reference(raw)
    text = out.read_bytes().decode("utf-8")
    assert text.startswith("\ufeff中文边界：𠮷野家\r\n")
    assert "\ufffd" not in text
    assert text.count("\ufeff") == 1
    assert "已跳过自整理/门禁" in captured.err


def test_stream_peak_memory_bounded_and_stats_schema(tmp_path, capsys):
    raw = _large_raw()
    rc, _, out = _run_stream(tmp_path, "big.md", raw, chunk_size=64 * 1024, stats=True)
    captured = capsys.readouterr()

    assert rc == 0
    assert out.read_bytes() == _whole_file_reference(raw)
    lines = captured.out.strip().splitlines()
    assert len(lines) == 1
    stats = json.loads(lines[0])
    assert set(stats) == {"input_bytes", "output_bytes", "elapsed_ms", "peak_kb"}
    assert stats["input_bytes"] == len(raw)
    assert stats["output_bytes"] == out.stat().st_size
    assert stats["elapsed_ms"] >= 0
    assert 0 < stats["peak_kb"] * 1024 < len(raw) // 2


def test_stream_max_bytes_truncates_and_fail_on_large(tmp_path, capsys):
    raw = b"\xef\xbb\xbf" + "中文测试内容\r\n".encode("utf-8") * 100
    rc, _, out = _run_stream(tmp_path, "cut.txt", raw, chunk_size=7, max_bytes=50)
    captured = capsys.readouterr()

    assert rc == 0
    assert out.stat().st_size <= 50
    text = out.read_text(encoding="utf-8")
    assert "中文测试" in text and "\ufffd" not in text
    assert "截断" in captured.err

    out_fail = tmp_path / "cut_fail.md"
    mod = load_script("convert")
    rc2 = mod.run(str(tmp_path / "cut.txt"), str(out_fail), stream=True,
                  max_bytes=10, fail_on_large=True)
    captured2 = capsys.readouterr()
    assert rc2 == 1
    assert not out_fail.exists()
    assert "--max-bytes" in captured2.err and "超过" in captured2.err


def test_stream_progress_only_on_stderr(tmp_path, capsys):
    raw = ("进度测试中文\r\n" * 60000).encode("utf-8")
    rc, _, _ = _run_stream(tmp_path, "progress.txt", raw, chunk_size=64 * 1024, progress=0.5)
    captured = capsys.readouterr()

    assert rc == 0
    assert captured.out == ""
    progress_lines = [ln for ln in captured.err.splitlines() if "[进度]" in ln]
    assert len(progress_lines) >= 2
    assert all("MB" in ln and "%" in ln for ln in progress_lines)


def test_stream_rejects_html_with_exit_code_1(tmp_path):
    src = tmp_path / "page.html"
    src.write_text("<html><body><h1>Hello</h1></body></html>", encoding="utf-8")
    out = tmp_path / "page.md"
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "convert.py"), str(src), "-o", str(out), "--stream"],
        capture_output=True, check=False)
    err = proc.stderr.decode("utf-8", "replace")

    assert proc.returncode == 1
    assert "--stream" in err and ".html" in err
    assert "Traceback" not in err
    assert not out.exists()


def test_stream_same_file_does_not_truncate_input(tmp_path):
    """回归 #31：--stream 输入输出同文件不得清空输入，且保留权限。"""
    import os as _os
    import stat as _stat

    convert = load_script("convert")
    src = tmp_path / "same.txt"
    src.write_text("第一行内容\n第二行内容\n", encoding="utf-8")
    _os.chmod(src, 0o640)
    info = convert.stream_text_file(str(src), str(src))
    assert info["has_content"] is True
    out = src.read_text(encoding="utf-8")
    assert "第一行内容" in out and "第二行内容" in out
    assert _stat.S_IMODE(_os.stat(src).st_mode) == 0o640
