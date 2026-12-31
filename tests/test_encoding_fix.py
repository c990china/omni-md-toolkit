# -*- coding: utf-8 -*-
"""编码探测与修复 encoding_fix：探测、转换、就地备份、check 退出码、边界。"""
import json

from conftest import load_script

encoding_fix = load_script("encoding_fix")


def run(capsys, *argv):
    rc = encoding_fix.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def utf8_text(path):
    return path.read_bytes().decode("utf-8")


# ---------------------------------------------------------------- 探测

def test_detect_bom_variants(tmp_path):
    le = tmp_path / "le.txt"
    be = tmp_path / "be.txt"
    u32 = tmp_path / "u32.txt"
    le.write_bytes(b"\xff\xfe" + "中文".encode("utf-16-le"))
    be.write_bytes(b"\xfe\xff" + "中文".encode("utf-16-be"))
    u32.write_bytes(b"\x00\x00\xfe\xff" + "中文".encode("utf-32-be"))

    d = encoding_fix.detect_file(str(le))
    assert d["encoding"] == "utf-16-le" and d["bom"] == "utf-16-le" and d["confidence"] == 1.0
    d = encoding_fix.detect_file(str(be))
    assert d["encoding"] == "utf-16-be" and d["bom"] == "utf-16-be"
    d = encoding_fix.detect_file(str(u32))
    assert d["encoding"] == "utf-32-be" and d["bom"] == "utf-32-be"


def test_detect_utf8_sig(tmp_path):
    p = tmp_path / "sig.txt"
    p.write_bytes(b"\xef\xbb\xbf" + "你好\n".encode("utf-8"))
    d = encoding_fix.detect_bytes(p.read_bytes())
    assert d["encoding"] == "utf-8"
    assert d["bom"] == "utf-8"
    assert d["confidence"] == 1.0


def test_detect_gbk_scored_above_latin1(tmp_path):
    p = tmp_path / "gbk.txt"
    p.write_bytes("中文测试编码\n第二行\n".encode("gbk"))
    d = encoding_fix.detect_file(str(p))
    assert d["encoding"] == "gb18030"
    assert d["confidence"] >= encoding_fix.MIN_CONFIDENCE


def test_detect_latin1(tmp_path):
    p = tmp_path / "latin.txt"
    p.write_bytes("café résumé naïve\n".encode("latin-1"))
    d = encoding_fix.detect_file(str(p))
    assert d["encoding"] == "latin-1"
    assert 0.0 < d["confidence"] <= 1.0


# ---------------------------------------------------------------- 转换

def test_convert_gbk_to_utf8_file_and_json_schema(tmp_path, capsys):
    src = tmp_path / "gbk.txt"
    out = tmp_path / "out.txt"
    text = "中文测试编码\n第二行\n"
    src.write_bytes(text.encode("gbk"))

    rc, stdout, err = run(capsys, src, "-o", out, "--json")
    assert rc == 0 and err == ""
    assert utf8_text(out) == text
    assert out.read_bytes() == text.encode("utf-8")

    report = json.loads(stdout)
    assert set(report) == {"file", "detected", "confidence", "bom",
                           "converted_to", "newline", "changed"}
    assert report["file"] == str(src)
    assert report["detected"] == "gb18030"
    assert report["bom"] is None
    assert report["converted_to"] == "utf-8"
    assert report["newline"] == "lf"
    assert report["changed"] is True


def test_convert_strips_utf8_bom_by_default(tmp_path, capsys):
    src = tmp_path / "sig.txt"
    out = tmp_path / "out.txt"
    src.write_bytes(b"\xef\xbb\xbf" + "你好\n".encode("utf-8"))
    rc, stdout, _ = run(capsys, src, "-o", out, "--json")
    assert rc == 0
    assert out.read_bytes() == "你好\n".encode("utf-8")
    assert json.loads(stdout)["bom"] == "utf-8"
    # --keep-bom 时输出带 UTF-8 BOM
    out2 = tmp_path / "out2.txt"
    rc, stdout, _ = run(capsys, src, "-o", out2, "--keep-bom", "--json")
    assert rc == 0
    assert out2.read_bytes() == b"\xef\xbb\xbf" + "你好\n".encode("utf-8")
    assert json.loads(stdout)["bom"] == "utf-8"


def test_convert_utf16_and_utf32(tmp_path, capsys):
    for name, bom, codec in (
        ("u16le.txt", b"\xff\xfe", "utf-16-le"),
        ("u16be.txt", b"\xfe\xff", "utf-16-be"),
        ("u32le.txt", b"\xff\xfe\x00\x00", "utf-32-le"),
    ):
        src = tmp_path / name
        out = tmp_path / ("out_" + name)
        text = "第一行\r\n第二行\r\n"
        src.write_bytes(bom + text.encode(codec))
        rc, _, err = run(capsys, src, "-o", out)
        assert rc == 0, err
        assert out.read_bytes() == text.encode("utf-8")


def test_convert_latin1(tmp_path, capsys):
    src = tmp_path / "latin.txt"
    out = tmp_path / "out.txt"
    text = "café résumé naïve\n"
    src.write_bytes(text.encode("latin-1"))
    rc, _, _ = run(capsys, src, "-o", out)
    assert rc == 0
    assert out.read_bytes() == text.encode("utf-8")


def test_default_output_is_stdout(capfd, tmp_path):
    src = tmp_path / "gbk.txt"
    src.write_bytes("输出到标准输出\n".encode("gbk"))
    rc = encoding_fix.main([str(src)])
    captured = capfd.readouterr()
    assert rc == 0
    assert "输出到标准输出" in captured.out


# ---------------------------------------------------------------- 就地与备份

def test_in_place_with_backup(tmp_path, capsys):
    src = tmp_path / "doc.txt"
    original = "中文内容\n".encode("gbk")
    src.write_bytes(original)
    rc, _, err = run(capsys, src, "--in-place", "--backup")
    assert rc == 0 and err == ""
    assert src.read_bytes() == "中文内容\n".encode("utf-8")
    bak = tmp_path / "doc.txt.bak"
    assert bak.is_file() and bak.read_bytes() == original


def test_in_place_without_backup_has_no_bak(tmp_path, capsys):
    src = tmp_path / "doc.txt"
    src.write_bytes("中文内容\n".encode("gbk"))
    rc, _, _ = run(capsys, src, "--in-place")
    assert rc == 0
    assert src.read_bytes() == "中文内容\n".encode("utf-8")
    assert not (tmp_path / "doc.txt.bak").exists()


# ---------------------------------------------------------------- check 退出码

def test_check_exit_codes_and_no_modification(tmp_path, capsys):
    ok = tmp_path / "ok.txt"
    ok.write_bytes("正常 UTF-8\n".encode("utf-8"))
    rc, out, _ = run(capsys, ok, "--check")
    assert rc == 0 and "utf-8" in out

    bad = tmp_path / "gbk.txt"
    payload = "非 UTF-8\n".encode("gbk")
    bad.write_bytes(payload)
    rc, out, _ = run(capsys, bad, "--check", "--json")
    assert rc == 1
    report = json.loads(out)
    assert report["detected"] == "gb18030"
    assert report["converted_to"] is None
    assert report["changed"] is True
    assert bad.read_bytes() == payload


def test_check_binary_is_rejected(tmp_path, capsys):
    bad = tmp_path / "bin.dat"
    bad.write_bytes(b"abc\x00def")
    rc, _, err = run(capsys, bad, "--check")
    assert rc == 1
    assert "不是文本" in err and "Traceback" not in err


# ---------------------------------------------------------------- 换行

def test_newline_keep_lf_crlf(tmp_path, capsys):
    src = tmp_path / "crlf.txt"
    src.write_bytes(b"a\r\nb\r\n")
    keep = tmp_path / "keep.txt"
    lf = tmp_path / "lf.txt"
    crlf = tmp_path / "crlf_out.txt"

    rc, _, _ = run(capsys, src, "-o", keep)
    assert rc == 0 and keep.read_bytes() == b"a\r\nb\r\n"

    rc, _, _ = run(capsys, src, "-o", lf, "--newline", "lf")
    assert rc == 0 and lf.read_bytes() == b"a\nb\n"

    lf_src = tmp_path / "lf.txt.src"
    lf_src.write_bytes(b"a\nb\n")
    rc, stdout, _ = run(capsys, lf_src, "-o", crlf, "--newline", "crlf", "--json")
    assert rc == 0 and crlf.read_bytes() == b"a\r\nb\r\n"
    assert json.loads(stdout)["newline"] == "crlf"


# ---------------------------------------------------------------- 边界

def test_empty_file(tmp_path, capsys):
    src = tmp_path / "empty.txt"
    src.write_bytes(b"")
    rc, out, _ = run(capsys, src, "--check", "--json")
    assert rc == 0
    report = json.loads(out)
    assert report["detected"] == "utf-8"
    assert report["newline"] == "none"
    assert report["changed"] is False
    out_file = tmp_path / "out.txt"
    rc, _, _ = run(capsys, src, "-o", out_file)
    assert rc == 0 and out_file.read_bytes() == b""


def test_binary_rejected_without_output(tmp_path, capsys):
    src = tmp_path / "bin.dat"
    src.write_bytes(b"\x00\x01\x02hello")
    out = tmp_path / "out.txt"
    rc, _, err = run(capsys, src, "-o", out)
    assert rc == 1
    assert "不是文本" in err and "Traceback" not in err
    assert not out.exists()


def test_undetectable_bytes_clean_error(tmp_path, capsys):
    src = tmp_path / "junk.bin"
    src.write_bytes(b"\x80\x81\x82\x83\x84\x85\x86\x87")
    rc, _, err = run(capsys, src)
    assert rc == 1
    assert "无法判定编码" in err and "Traceback" not in err


def test_in_place_conflicts_and_backup_requires_in_place(tmp_path, capsys):
    src = tmp_path / "a.txt"
    src.write_bytes(b"hi\n")
    rc, _, err = run(capsys, src, "--in-place", "-o", tmp_path / "b.txt")
    assert rc == 2 and "--in-place" in err
    rc, _, err = run(capsys, src, "--backup")
    assert rc == 2 and "--backup" in err


def test_report_human_readable(tmp_path, capsys):
    src = tmp_path / "gbk.txt"
    src.write_bytes("中文\n".encode("gbk"))
    rc, out, _ = run(capsys, src, "--check", "--report")
    assert rc == 1
    assert "gb18030" in out and "置信度" in out and "BOM" in out


# ---------------------------------------------------------------- 流式边界

def test_streaming_multibyte_and_crlf_across_chunk_boundaries(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(encoding_fix, "CHUNK_SIZE", 7)
    src = tmp_path / "big_gbk.txt"
    out = tmp_path / "big_utf8.txt"
    lines = ["第%d行：中文测试编码\r\n" % i for i in range(200)]
    text = "".join(lines)
    src.write_bytes(text.encode("gbk"))

    rc, _, err = run(capsys, src, "-o", out, "--newline", "lf")
    assert rc == 0, err
    assert out.read_bytes() == text.replace("\r\n", "\n").encode("utf-8")


def test_write_converted_preserves_mode_on_overwrite(tmp_path):
    """回归 #45：就地写回保留原权限，不被 mkstemp 的 0600 覆盖。"""
    import os as _os
    import stat as _stat
    mod = load_script("encoding_fix")
    src = tmp_path / "a.md"
    src.write_bytes("héllo\n".encode("utf-8"))
    _os.chmod(src, 0o664)
    mod.write_converted(str(src), str(src), "utf-8", False, False, "lf")
    assert _stat.S_IMODE(_os.stat(src).st_mode) == 0o664
