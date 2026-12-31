"""bundle_export：Markdown + 本地资源离线打包、SHA-256 清单与 --verify 核验。"""
import hashlib
import json
import os
import zipfile

import pytest

from conftest import load_script


def _mod():
    return load_script("bundle_export")


def _run(mod, capsys, *args):
    rc = mod.main([str(a) for a in args])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_from_zip(zip_path):
    with zipfile.ZipFile(zip_path) as zf:
        return json.loads(zf.read("checksums.json").decode("utf-8"))


def _rewrite_zip(src, dst, edits=None, remove=None, extra=None, edit_manifest=None):
    edits = edits or {}
    remove = set(remove or [])
    extra = extra or {}
    with zipfile.ZipFile(src) as zin:
        items = [(i.filename, zin.read(i)) for i in zin.infolist()]
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in items:
            if name in remove:
                continue
            if name in edits:
                data = edits[name]
            if name == "checksums.json" and edit_manifest is not None:
                data = edit_manifest(data)
            zout.writestr(name, data)
        for name, data in extra.items():
            zout.writestr(name, data)
    return dst


def _make_sample(root):
    _write(root / "说明.md",
           "# 说明\n\n![封面](<images/封面 图.png> \"标题\")\n\n"
           "![图标](assets/pic.svg \"图标\")\n"
           "![](images/a%20b.png)\n"
           "<img src=\"assets/pic.svg\" width=\"10\">\n"
           "[外链](https://example.com/x.png)\n"
           "```md\n![示例](images/ignored.png)\n```\n"
           "行内 `![inline](images/inline.png)`\n")
    _write(root / "images" / "封面 图.png", b"\x89PNG\r\n\x1a\ncover")
    _write(root / "images" / "a b.png", b"\x89PNG\r\n\x1a\nspace")
    _write(root / "assets" / "pic.svg", "<svg/>")
    _write(root / "images" / "ignored.png", b"ignore-me")
    _write(root / "images" / "inline.png", b"inline")
    _write(root / "sub" / "draft.md", "# Draft\n\n引用 `../images/a b.png` 不存在也无妨\n")
    return root


def test_bundle_collects_docs_and_referenced_assets(tmp_path, capsys):
    mod = _mod()
    root = _make_sample(tmp_path / "语料 目录")
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    rc, out, err = _run(mod, capsys, root, "--json")
    assert rc == 0
    payload = json.loads(out)
    zip_path = payload["zip"]
    assert payload["files"] == 5 and payload["docs"] == 2 and payload["assets"] == 3
    manifest = _manifest_from_zip(zip_path)
    assert manifest["algorithm"] == "sha256" and manifest["files"] == 5
    paths = [e["path"] for e in manifest["entries"]]
    assert paths == sorted(paths)
    assert set(paths) == {
        "assets/pic.svg", "images/a b.png", "images/封面 图.png", "说明.md",
        "sub/draft.md",
    }
    assert {e["kind"] for e in manifest["entries"] if e["path"].endswith(".md")} == {"doc"}
    assert {e["kind"] for e in manifest["entries"] if not e["path"].endswith(".md")} == {"asset"}
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
    assert names[-1] == "checksums.json"
    assert "images/ignored.png" not in names and "images/inline.png" not in names
    assert "外链" in err or "example.com" in err
    assert payload["bytes"] == sum(e["bytes"] for e in manifest["entries"])
    assert before == {p: p.read_bytes() for p in before}


def test_unpack_hashes_verify_and_deterministic(tmp_path, capsys):
    mod = _mod()
    root = _make_sample(tmp_path / "src")
    out1 = tmp_path / "one.zip"
    out2 = tmp_path / "two.zip"
    rc, _, _ = _run(mod, capsys, root, "-o", out1, "--json")
    assert rc == 0
    rc, _, _ = _run(mod, capsys, root, "--out", out2, "--json")
    assert rc == 0
    assert out1.read_bytes() == out2.read_bytes()

    unpacked = tmp_path / "unpacked"
    with zipfile.ZipFile(out1) as zf:
        zf.extractall(unpacked)
    manifest = _manifest_from_zip(out1)
    unpacked_files = sorted(
        p.relative_to(unpacked).as_posix()
        for p in unpacked.rglob("*") if p.is_file() and p.name != "checksums.json")
    assert unpacked_files == [e["path"] for e in manifest["entries"]]
    for entry in manifest["entries"]:
        target = unpacked / entry["path"]
        assert _sha(target) == entry["sha256"]
        assert target.stat().st_size == entry["bytes"]

    rc, out, _ = _run(mod, capsys, "--verify", out1, "--json")
    result = json.loads(out)
    assert rc == 0 and result["ok"] is True
    assert result["checked"] == len(manifest["entries"])
    assert result["mismatches"] == result["missing"] == result["extra"] == result["unsafe"] == []
    assert "\n" not in out.strip()


def test_verify_detects_mismatch_missing_extra(tmp_path, capsys):
    mod = _mod()
    root = _make_sample(tmp_path / "src")
    original = tmp_path / "orig.zip"
    rc, _, _ = _run(mod, capsys, root, "-o", original, "--json")
    assert rc == 0

    tampered = _rewrite_zip(
        original, tmp_path / "tampered.zip",
        edits={"images/a b.png": b"\x89PNG-tampered"})
    rc, out, _ = _run(mod, capsys, "--verify", tampered, "--json")
    result = json.loads(out)
    assert rc == 1 and result["ok"] is False
    assert "images/a b.png" in result["mismatches"]

    removed = _rewrite_zip(original, tmp_path / "removed.zip", remove={"assets/pic.svg"})
    rc, out, _ = _run(mod, capsys, "--verify", removed, "--json")
    result = json.loads(out)
    assert rc == 1 and "assets/pic.svg" in result["missing"]

    extra = _rewrite_zip(original, tmp_path / "extra.zip",
                         extra={"sneaky.txt": b"extra"})
    rc, out, _ = _run(mod, capsys, "--verify", extra, "--json")
    result = json.loads(out)
    assert rc == 1 and "sneaky.txt" in result["extra"]

    def drop_from_manifest(data):
        payload = json.loads(data.decode("utf-8"))
        payload["entries"] = [e for e in payload["entries"] if e["path"] != "说明.md"]
        payload["files"] = len(payload["entries"])
        return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")

    dropped = _rewrite_zip(original, tmp_path / "dropped.zip", edit_manifest=drop_from_manifest)
    rc, out, _ = _run(mod, capsys, "--verify", dropped, "--json")
    result = json.loads(out)
    assert rc == 1 and "说明.md" in result["extra"]


def test_verify_detects_unsafe_arcname(tmp_path, capsys):
    mod = _mod()
    bad = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(bad, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("checksums.json", json.dumps(
            {"algorithm": "sha256", "files": 0, "entries": []}))
        zf.writestr("../evil.md", b"evil")
    rc, out, _ = _run(mod, capsys, "--verify", bad, "--json")
    result = json.loads(out)
    assert rc == 1 and result["ok"] is False
    assert "../evil.md" in result["unsafe"]


def test_no_assets_all_assets_and_asset_ext(tmp_path, capsys):
    mod = _mod()
    root = tmp_path / "src"
    _write(root / "a.md", "![x](p.png)\n[y](p.bin)\n")
    _write(root / "p.png", b"png")
    _write(root / "p.bin", b"bin")
    _write(root / "unused.jpg", b"jpg")

    rc, out, _ = _run(mod, capsys, root, "--no-assets", "--json")
    payload = json.loads(out)
    assert rc == 0 and payload["docs"] == 1 and payload["assets"] == 0
    with zipfile.ZipFile(payload["zip"]) as zf:
        assert zf.namelist() == ["a.md", "checksums.json"]

    rc, out, _ = _run(mod, capsys, root, "--asset-ext", ".png,.jpg", "--all-assets", "--json")
    payload = json.loads(out)
    assert payload["assets"] == 2
    manifest = _manifest_from_zip(payload["zip"])
    asset_paths = {e["path"] for e in manifest["entries"] if e["kind"] == "asset"}
    assert asset_paths == {"p.png", "unused.jpg"}

    rc, out, _ = _run(mod, capsys, root, "--asset-ext", ".bin", "--json")
    payload = json.loads(out)
    manifest = _manifest_from_zip(payload["zip"])
    assert [e["path"] for e in manifest["entries"] if e["kind"] == "asset"] == ["p.bin"]


def test_ext_ignore_recursive_and_skip_dirs(tmp_path, capsys):
    mod = _mod()
    root = tmp_path / "src"
    _write(root / "a.txt", "# TXT\n")
    _write(root / "b.md", "# MD\n")
    _write(root / "sub" / "deep.md", "# Deep\n")
    _write(root / "skip" / "ignored.md", "# Ignored\n")
    _write(root / ".git" / "git.md", "# git\n")
    _write(root / "_drafts" / "draft.md", "# draft\n")
    _write(root / "sub" / "_private" / "p.md", "# p\n")
    _write(root / ".hidden" / "h.md", "# hidden\n")

    rc, out, _ = _run(mod, capsys, root, "--ext", ".txt", "--json")
    payload = json.loads(out)
    assert rc == 0 and payload["docs"] == 1
    manifest = _manifest_from_zip(payload["zip"])
    assert [e["path"] for e in manifest["entries"]] == ["a.txt"]

    rc, out, _ = _run(mod, capsys, root, "--ignore", "skip", "--json")
    payload = json.loads(out)
    paths = {e["path"] for e in _manifest_from_zip(payload["zip"])["entries"]}
    assert "skip/ignored.md" not in paths
    assert "a.txt" not in paths and "b.md" in paths and "sub/deep.md" in paths
    assert not any(p.startswith(".git") or p.startswith("_") or "/_private/" in p for p in paths)
    assert ".hidden/h.md" in paths

    rc, out, _ = _run(mod, capsys, root, "--no-recursive", "--json")
    payload = json.loads(out)
    paths = {e["path"] for e in _manifest_from_zip(payload["zip"])["entries"]}
    assert paths == {"b.md"}

    rc, out, _ = _run(mod, capsys, root, "--recursive", "--json")
    payload = json.loads(out)
    paths = {e["path"] for e in _manifest_from_zip(payload["zip"])["entries"]}
    assert "sub/deep.md" in paths


def test_level_checksums_external_json_and_human_output(tmp_path, capsys):
    mod = _mod()
    root = tmp_path / "src"
    _write(root / "a.md", "# A\n" + ("重复内容 " * 200) + "\n")
    ext_checksums = tmp_path / "nested" / "dir" / "sums.json"

    rc, out, _ = _run(mod, capsys, root, "--level", "0", "--checksums", ext_checksums, "--json")
    payload = json.loads(out)
    assert rc == 0 and payload["checksums"] == str(ext_checksums)
    assert ext_checksums.is_file()
    assert json.loads(ext_checksums.read_text(encoding="utf-8")) == _manifest_from_zip(payload["zip"])

    rc, _, _ = _run(mod, capsys, root, "--level", "9", "-o", root / "_bundle_export" / "x.zip")
    assert rc == 0
    level9_zip = root / "_bundle_export" / "x.zip"
    rc, out, _ = _run(mod, capsys, "--verify", level9_zip)
    assert rc == 0 and "通过" in out

    root2 = tmp_path / "src2"
    _write(root2 / "a.md", "# A\n")
    rc, out, err = _run(mod, capsys, root2, "--level", "5")
    assert rc == 1 and "level" in err and out == "" and not (root2 / "_bundle_export").exists()

    rc, out, _ = _run(mod, capsys, root)
    assert rc == 0 and "打包" in out and "文档 1" in out


def test_verify_with_external_checksums_override(tmp_path, capsys):
    mod = _mod()
    root = tmp_path / "src"
    _write(root / "a.md", "# A\n")
    ext = tmp_path / "ext.json"
    rc, out, _ = _run(mod, capsys, root, "-o", tmp_path / "z.zip", "--checksums", ext, "--json")
    assert rc == 0
    no_manifest = _rewrite_zip(tmp_path / "z.zip", tmp_path / "nomani.zip",
                               remove={"checksums.json"})
    rc, out, err = _run(mod, capsys, "--verify", no_manifest, "--json")
    assert rc == 1 and "checksums.json" in err
    rc, out, _ = _run(mod, capsys, "--verify", no_manifest, "--checksums", ext, "--json")
    assert rc == 0 and json.loads(out)["ok"] is True


def test_empty_dir_zero_byte_and_special_filenames(tmp_path, capsys):
    mod = _mod()
    empty = tmp_path / "empty"
    empty.mkdir()
    rc, out, _ = _run(mod, capsys, empty, "--json")
    payload = json.loads(out)
    assert rc == 0 and payload["files"] == 0 and payload["bytes"] == 0
    with zipfile.ZipFile(payload["zip"]) as zf:
        assert zf.namelist() == ["checksums.json"]
        assert json.loads(zf.read("checksums.json"))["entries"] == []
    rc, out, _ = _run(mod, capsys, "--verify", payload["zip"], "--json")
    assert rc == 0 and json.loads(out)["ok"] is True

    root = tmp_path / "edge"
    _write(root / "zero.md", b"")
    _write(root / "中文 名 😀" / "深" / "1" / "2" / "3" / "deep.md", "# 深\n")
    _write(root / "a" / "same.md", "# A\n")
    _write(root / "b" / "same.md", "# B\n")
    _write(root / "bom.md", b"\xef\xbb\xbf# BOM\r\n\r\n![p](pic.png)\r\n")
    _write(root / "pic.png", b"pngdata")
    _write(root / "bad.md", b"\xff\xfe\x00broken")
    rc, out, err = _run(mod, capsys, root, "--json")
    payload = json.loads(out)
    assert rc == 0 and payload["docs"] == 5 and payload["assets"] == 1
    assert "非 UTF-8" in err and "bad.md" in err
    manifest = _manifest_from_zip(payload["zip"])
    by_path = {e["path"]: e for e in manifest["entries"]}
    assert by_path["zero.md"]["sha256"] == hashlib.sha256(b"").hexdigest()
    assert by_path["zero.md"]["bytes"] == 0
    assert "中文 名 😀/深/1/2/3/deep.md" in by_path
    assert by_path["a/same.md"]["sha256"] != by_path["b/same.md"]["sha256"]
    assert "pic.png" in by_path
    with zipfile.ZipFile(payload["zip"]) as zf:
        assert zf.read("bom.md") == (root / "bom.md").read_bytes()
    rc, out, _ = _run(mod, capsys, "--verify", payload["zip"], "--json")
    assert rc == 0 and json.loads(out)["ok"] is True


def test_external_escape_and_missing_refs_warn_without_failing(tmp_path, capsys):
    mod = _mod()
    root = tmp_path / "src"
    _write(root / "a.md",
           "[ext](https://example.com/a.png)\n"
           "[escape](../outside.png)\n"
           "[missing](nope.png)\n"
           "[ok](ok.png)\n")
    _write(tmp_path / "outside.png", b"outside")
    _write(root / "ok.png", b"ok")
    rc, out, err = _run(mod, capsys, root, "--json")
    payload = json.loads(out)
    assert rc == 0 and payload["assets"] == 1
    paths = {e["path"] for e in _manifest_from_zip(payload["zip"])["entries"]}
    assert "ok.png" in paths and "outside.png" not in paths and "nope.png" not in paths
    assert "外部链接" in err and "越界" in err and "引用不存在" in err


def test_symlink_skipped(tmp_path, capsys):
    mod = _mod()
    root = tmp_path / "src"
    _write(root / "a.md", "# A\n")
    target = _write(tmp_path / "outside" / "secret.png", b"secret")
    link = root / "link.png"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("当前系统无法创建符号链接")
    rc, out, err = _run(mod, capsys, root, "--all-assets", "--json")
    payload = json.loads(out)
    assert rc == 0 and payload["assets"] == 0
    with zipfile.ZipFile(payload["zip"]) as zf:
        assert "link.png" not in zf.namelist()
    assert "符号链接" in err


def test_error_cases_clean_chinese_no_partial_zip(tmp_path, capsys):
    mod = _mod()
    rc, out, err = _run(mod, capsys, tmp_path / "missing")
    assert rc == 1 and "目录不存在" in err and out == ""

    as_file = _write(tmp_path / "file.md", "# f\n")
    rc, _, err = _run(mod, capsys, as_file)
    assert rc == 1 and "不是目录" in err

    root = tmp_path / "src"
    _write(root / "a.md", "# A\n")
    existing_dir = tmp_path / "outdir"
    existing_dir.mkdir()
    rc, _, err = _run(mod, capsys, root, "--out", existing_dir)
    assert rc == 1 and "已有目录" in err

    out_parent = tmp_path / "clean_out"
    rc, _, err = _run(mod, capsys, root, "-o", out_parent / "x.zip", "--level", "3")
    assert rc == 1 and "level" in err
    assert not out_parent.exists()

    corrupt = _write(tmp_path / "corrupt.zip", b"not a zip")
    rc, _, err = _run(mod, capsys, "--verify", corrupt)
    assert rc == 1 and "损坏" in err

    rc, _, err = _run(mod, capsys, "--verify", tmp_path / "nope.zip")
    assert rc == 1 and "ZIP 不存在" in err


def test_invalid_manifest_clean_error(tmp_path, capsys):
    mod = _mod()
    root = tmp_path / "src"
    _write(root / "a.md", "# A\n")
    rc, out, _ = _run(mod, capsys, root, "--json")
    zip_path = json.loads(out)["zip"]

    bad_json = _rewrite_zip(
        zip_path, tmp_path / "badjson.zip",
        edits={"checksums.json": b"{not json"})
    rc, _, err = _run(mod, capsys, "--verify", bad_json)
    assert rc == 1 and "合法 JSON" in err

    bad_struct = _rewrite_zip(
        zip_path, tmp_path / "badstruct.zip",
        edits={"checksums.json": json.dumps({"algorithm": "sha256"}).encode("utf-8")})
    rc, _, err = _run(mod, capsys, "--verify", bad_struct)
    assert rc == 1 and "entries" in err

    rc, _, err = _run(mod, capsys, "--verify", zip_path, "--checksums", tmp_path / "no.json")
    assert rc == 1 and "校验清单不存在" in err


def test_bundle_export_registered_in_cli():
    from omni_md_toolkit import cli

    assert "bundle_export" in cli.COMMANDS
    assert (cli.scripts_dir() / "bundle_export.py").is_file()
