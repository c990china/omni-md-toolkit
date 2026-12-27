"""ocr_llm 批量模式：目录扫描、断点续跑、自动合并、dry-run、失败隔离与 json 摘要。"""
import json
import struct
import zlib
from pathlib import Path

from conftest import load_script

ol = load_script("ocr_llm")


def make_png(path):
    """写一个最小的合法 1x1 PNG（纯标准库，不依赖 Pillow / 真实 PDF）。"""
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    raw = b"\x00\xff\x00\x00"          # 过滤字节 0 + RGB 一个像素
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def write_draft(src_path, text, idx=1):
    pdir = Path(ol.pages_dir_for(str(src_path)))
    pdir.mkdir(parents=True, exist_ok=True)
    draft = Path(ol.page_draft_path(str(pdir), idx))
    with open(draft, "w", encoding="utf-8") as f:
        f.write(text)
    return pdir, draft


def run(capsys, *argv):
    rc = ol.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


# ---------------------------------------------------------------- 批量渲染 + 作业单

def test_batch_renders_images_and_prints_combined_handoff(tmp_path, capsys):
    d = tmp_path / "batch"
    a = make_png(d / "a.png")
    b = make_png(d / "sub" / "b.png")

    rc, out, err = run(capsys, "--dir", d)

    assert rc == 2 and out == ""
    for src in (a, b):
        pdir = Path(ol.pages_dir_for(str(src)))
        assert (pdir / "page_01.png").is_file()
        assert (pdir / "manifest.json").is_file()
    assert not list(d.rglob("*.ocr_manifest.json"))          # 不新建额外 manifest
    assert err.count("[视觉识别] 扫描页") == 2               # 每份作业单沿用 handoff 格式
    assert "总页数 1；已识别 0；待识别 1" in err
    assert "page_01_ocr.md" in err and str(a) in err and str(b) in err


def test_batch_ext_filter_limits_sources(tmp_path, capsys):
    d = tmp_path / "batch"
    make_png(d / "a.png")
    make_png(d / "c.jpg")
    (d / "b.txt").write_text("ignore", encoding="utf-8")

    rc, _out, err = run(capsys, "--dir", d, "--ext", ".png", "--render-only")

    assert rc == 2
    assert (d / "_pages" / "a" / "page_01.png").is_file()
    assert not (d / "_pages" / "c").exists()
    assert "c.jpg" not in err

    rc, _out, err = run(capsys, "--dir", d, "--ext", ".txt")
    assert rc == 1 and "不支持的扩展名" in err and "Traceback" not in err


# ---------------------------------------------------------------- 断点续跑

def test_resume_skips_existing_drafts_without_rerendering(tmp_path, capsys):
    d = tmp_path / "batch"
    a = make_png(d / "a.png")
    pdir, draft = write_draft(a, "已有识别稿")
    stale = pdir / "page_01.png"
    stale.write_bytes(b"stale-page")

    rc, _out, err = run(capsys, "--dir", d, "--render-only", "--json")

    assert rc == 0
    assert "跳过渲染" in err and "已就绪" in err
    assert stale.read_bytes() == b"stale-page"             # 没有重新渲染页面
    assert draft.read_text(encoding="utf-8") == "已有识别稿"
    summary = json.loads(_out)
    assert summary == {"processed": 0, "skipped": 1, "failed": 0,
                       "total": 1, "pages_todo": 0, "pages_done": 1}


def test_force_rerenders_page_images_but_keeps_drafts(tmp_path, capsys):
    d = tmp_path / "batch"
    a = make_png(d / "a.png")
    pdir, draft = write_draft(a, "模型写的稿子")
    stale = pdir / "page_01.png"
    stale.write_bytes(b"stale-page")

    rc, out, _err = run(capsys, "--dir", d, "--force", "--render-only", "--json")

    assert rc == 0
    assert stale.read_bytes() == a.read_bytes()            # 页面被重写
    assert draft.read_text(encoding="utf-8") == "模型写的稿子"   # 逐页稿不动
    summary = json.loads(out)
    assert summary["processed"] == 1 and summary["skipped"] == 0


# ---------------------------------------------------------------- 自动合并与 --out

def test_complete_drafts_are_merged_automatically_into_out_dir(tmp_path, capsys):
    d = tmp_path / "batch"
    a = make_png(d / "a.png")
    write_draft(a, "# 标题\n\n这是识别出的正文。\n")
    out_dir = tmp_path / "merged"

    rc, out, _err = run(capsys, "--dir", d, "--out", out_dir, "--json")

    assert rc == 0
    merged = out_dir / "a.md"
    assert merged.is_file() and "这是识别出的正文。" in merged.read_text(encoding="utf-8")
    assert not (d / "a.md").exists()                       # --out 生效，不落源目录
    summary = json.loads(out)
    assert summary == {"processed": 0, "skipped": 1, "failed": 0,
                       "total": 1, "pages_todo": 0, "pages_done": 1}


def test_mixed_batch_json_summary_and_auto_merge(tmp_path, capsys):
    d = tmp_path / "batch"
    pending = make_png(d / "a.png")
    ready = make_png(d / "b.png")
    write_draft(ready, "# 已完成\n\n正文。\n")

    rc, out, err = run(capsys, "--dir", d, "--json")

    assert rc == 2
    assert (d / "b.md").is_file() and not (d / "a.md").exists()
    data = json.loads(out)
    assert set(data) == {"processed", "skipped", "failed", "total",
                         "pages_todo", "pages_done"}
    assert data == {"processed": 1, "skipped": 1, "failed": 0,
                    "total": 2, "pages_todo": 1, "pages_done": 1}
    assert "a.png" in err and err.count("[视觉识别] 扫描页") == 1
    assert str(pending) in err


# ---------------------------------------------------------------- dry-run / 边界

def test_dry_run_lists_progress_without_touching_disk(tmp_path, capsys):
    d = tmp_path / "batch"
    make_png(d / "a.png")
    b = make_png(d / "b.png")
    write_draft(b, "已有稿")

    out_dir = tmp_path / "dryout"
    rc, out, err = run(capsys, "--dir", d, "--dry-run", "--json", "--out", out_dir)

    assert rc == 0
    assert "dry-run" in err and "a.png" in err
    assert "总页数 1；已识别 0；待识别 1" in err
    assert "总页数 1；已识别 1；待识别 0" in err
    assert not (d / "_pages" / "a").exists()               # 待识别文件没有建目录/渲染
    assert not (d / "a.md").exists() and not (d / "b.md").exists()
    assert not out_dir.exists()                            # --out 目录也不提前创建
    data = json.loads(out)
    assert data == {"processed": 0, "skipped": 1, "failed": 0,
                    "total": 2, "pages_todo": 1, "pages_done": 1}


def test_dry_run_single_file_does_not_write(tmp_path, capsys):
    a = make_png(tmp_path / "one.png")
    rc, _out, err = run(capsys, "--dry-run", a)
    assert rc == 0
    assert "总页数 1；已识别 0；待识别 1" in err
    assert not (tmp_path / "_pages").exists()


def test_failed_source_does_not_abort_batch(tmp_path, capsys):
    d = tmp_path / "batch"
    good = make_png(d / "good.png")
    bad = d / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")

    rc, out, err = run(capsys, "--dir", d, "--json")

    assert rc == 1
    assert "[失败]" in err and "bad.pdf" in err and "[失败列表]" in err
    assert "[视觉识别] 扫描页" in err and str(good) in err
    assert (Path(ol.pages_dir_for(str(good))) / "page_01.png").is_file()
    data = json.loads(out)
    assert data["processed"] == 1 and data["failed"] == 1 and data["total"] == 2
    assert data["pages_todo"] == 1 and data["pages_done"] == 0


def test_batch_boundary_errors_are_clean(tmp_path, capsys):
    missing = tmp_path / "nope"
    rc, _out, err = run(capsys, "--dir", missing)
    assert rc == 1 and "目录不存在" in err and "Traceback" not in err

    empty = tmp_path / "empty"
    empty.mkdir()
    rc, _out, err = run(capsys, "--dir", empty)
    assert rc == 0 and "没有可处理" in err

    junk = tmp_path / "junk"
    junk.mkdir()
    (junk / "note.txt").write_text("x", encoding="utf-8")
    rc, _out, err = run(capsys, "--dir", junk)
    assert rc == 0 and "没有可处理" in err

    rc, _out, err = run(capsys, junk / "note.txt")
    assert rc == 1 and "不支持的文件类型" in err and "Traceback" not in err

    out_file = tmp_path / "outfile"
    out_file.write_text("not a dir", encoding="utf-8")
    write_draft(make_png(junk / "a.png"), "稿")
    rc, _out, err = run(capsys, "--dir", junk, "--out", out_file)
    assert rc == 1 and "--out 不是目录" in err and "Traceback" not in err


def test_merge_includes_drafts_beyond_stale_manifest(tmp_path):
    pdir = tmp_path / "pages"
    pdir.mkdir()
    (pdir / "page_01_ocr.md").write_text("第一页内容\n", encoding="utf-8")
    (pdir / "page_02_ocr.md").write_text("第二页内容\n", encoding="utf-8")
    (pdir / "manifest.json").write_text(
        json.dumps({"pages": [{"page": 1}]}), encoding="utf-8")

    md, missing = ol.merge_drafts(str(pdir))

    assert missing == []
    assert "第一页内容" in md and "第二页内容" in md


def test_single_file_with_dir_still_uses_single_path(tmp_path, capsys):
    d = tmp_path / "batch"
    a = make_png(d / "a.png")
    other = make_png(d / "other.png")

    rc, _out, err = run(capsys, "--dir", d, a, "--render-only")

    assert rc == 2
    assert (d / "_pages" / "a" / "page_01.png").is_file()
    assert not (d / "_pages" / "other").exists()
    assert str(a) in err and str(other) not in err
