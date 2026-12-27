# -*- coding: utf-8 -*-
"""RAG 分块内核（omni_md_toolkit.chunking）与 scripts/chunk.py 的离线测试。"""
import json
import subprocess
import sys
from pathlib import Path

from omni_md_toolkit.chunking import Chunk, check_coverage, chunk_markdown

REPO_ROOT = Path(__file__).resolve().parents[1]
CHUNK_SCRIPT = REPO_ROOT / "scripts" / "chunk.py"


def _run_script(*args):
    return subprocess.run(
        [sys.executable, str(CHUNK_SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


# ---------------------------------------------------------------- heading 策略

def test_heading_strategy_splits_by_h2_h3_and_tracks_path():
    md = (
        "# 手册\n\n"
        "## 安装\n\n"
        "安装步骤正文。\n\n"
        "### Windows\n\n"
        "Windows 专属说明。\n\n"
        "## 使用\n\n"
        "日常用法正文。\n"
    )
    chunks = chunk_markdown(md, strategy="heading", max_chars=2000, overlap_chars=0)
    assert len(chunks) == 3
    assert [c.heading_path for c in chunks] == [
        ["手册", "安装"],
        ["手册", "安装", "Windows"],
        ["手册", "使用"],
    ]
    assert "安装步骤正文" in chunks[0].text
    assert "Windows 专属说明" in chunks[1].text
    assert "日常用法正文" in chunks[2].text
    assert all(isinstance(c, Chunk) for c in chunks)


def test_heading_chunks_concat_equals_original_when_no_overlap():
    md = "# 标题\n\n## 小节一\n\n甲段文字。\n\n## 小节二\n\n乙段文字。\n"
    chunks = chunk_markdown(md, strategy="heading", max_chars=2000, overlap_chars=0)
    assert "".join(c.text for c in chunks) == md
    for c in chunks:
        assert md[c.char_start:c.char_end] == c.text
        assert c.heading_path is not None
        assert c.token_count >= 1
        assert c.oversize is False


def test_only_title_does_not_crash():
    md = "# 只有标题\n"
    chunks = chunk_markdown(md)
    assert len(chunks) == 1
    assert chunks[0].text == md
    assert chunks[0].heading_path == ["只有标题"]


def test_empty_and_whitespace_input_return_empty():
    assert chunk_markdown("") == []
    assert chunk_markdown("   \n\n\t\n") == []


# ---------------------------------------------------------------- 结构边界保护

def test_gfm_table_is_not_split_across_chunks():
    rows = ["| 列A | 列B |", "| --- | --- |"] + [
        f"| row_{i} | value_{i} |" for i in range(12)
    ]
    table = "\n".join(rows)
    md = f"## 数据表\n\n{table}\n\n表后说明。\n"
    chunks = chunk_markdown(md, strategy="heading", max_chars=80, overlap_chars=0)
    table_chunks = [c for c in chunks if "| 列A | 列B |" in c.text]
    assert len(table_chunks) == 1
    for row in rows:
        assert row in table_chunks[0].text
    assert table_chunks[0].oversize is True


def test_fenced_code_block_is_not_split_and_marked_oversize():
    code_body = "\n".join(f"line_{i} = {i}" for i in range(20))
    fence = f"```python\n{code_body}\n```"
    md = f"## 代码\n\n介绍文字。\n\n{fence}\n\n结尾说明。\n"
    chunks = chunk_markdown(md, strategy="heading", max_chars=80, overlap_chars=0)
    fence_chunks = [c for c in chunks if "```python" in c.text]
    assert len(fence_chunks) == 1
    assert fence in fence_chunks[0].text
    assert fence_chunks[0].oversize is True
    # 其余块不得混入半截代码行
    for c in chunks:
        if c is not fence_chunks[0]:
            assert "line_0 = 0" not in c.text


def test_chars_strategy_never_splits_inside_table_or_code():
    table = "\n".join(["| k | v |", "| --- | --- |"] + [f"| k{i} | v{i} |" for i in range(8)])
    fence = "```\n" + "\n".join(f"x{i} = {i}" for i in range(8)) + "\n```"
    md = f"开头段落。\n\n{table}\n\n中间段落。\n\n{fence}\n\n结尾段落。\n"
    chunks = chunk_markdown(md, strategy="chars", max_chars=60, overlap_chars=10)
    table_chunks = [c for c in chunks if "| k | v |" in c.text]
    fence_chunks = [c for c in chunks if "```" in c.text]
    assert len(table_chunks) == 1 and table in table_chunks[0].text
    assert len(fence_chunks) == 1 and fence in fence_chunks[0].text


def test_list_item_is_not_split():
    item = "- " + "这是一条很长的列表项内容，用来验证列表项不会被从中间断开。" * 4
    md = f"## 清单\n\n{item}\n\n- 第二条\n"
    chunks = chunk_markdown(md, strategy="heading", max_chars=60, overlap_chars=0)
    item_chunks = [c for c in chunks if "这是一条很长的列表项" in c.text]
    assert len(item_chunks) == 1
    assert item.strip() in item_chunks[0].text


def test_malformed_table_unequal_columns_does_not_crash():
    md = (
        "## 畸形表\n\n"
        "| a | b |\n"
        "| --- | --- |\n"
        "| 1 |\n"
        "| 2 | 3 | 4 |\n"
        "| only_one |\n"
    )
    chunks = chunk_markdown(md, max_chars=40, overlap_chars=0)
    assert chunks
    assert "".join(c.text for c in chunks) == md
    assert check_coverage(chunks, len(md))["ok"] is True


def test_code_kept_when_keep_code_true_and_splittable_when_disabled():
    fence = "```\n" + "\n".join(f"line {i} " + "x" * 10 for i in range(6)) + "\n```"
    md = fence
    kept = chunk_markdown(md, strategy="chars", max_chars=50, overlap_chars=0, keep_code=True)
    assert len(kept) == 1 and kept[0].oversize is True
    split = chunk_markdown(md, strategy="chars", max_chars=50, overlap_chars=0, keep_code=False)
    assert len(split) > 1
    assert all(len(c.text) <= 50 for c in split)


# ---------------------------------------------------------------- token 与 overlap

def test_token_strategy_respects_approx_token_limit():
    md = "\n\n".join(f"第 {i} 段：" + "内容" * 30 for i in range(8))
    chunks = chunk_markdown(md, strategy="token", max_tokens=25, overlap_tokens=0)
    assert chunks
    for c in chunks:
        assert c.oversize is False
        assert c.token_count <= 25
        assert len(c.text) == c.char_end - c.char_start


def test_token_strategy_keeps_oversized_table_intact():
    table = "\n".join(["| k | v |", "| --- | --- |"] + [f"| k{i} | v{i} |" for i in range(15)])
    chunks = chunk_markdown(table, strategy="token", max_tokens=10, overlap_tokens=0)
    assert len(chunks) == 1
    assert chunks[0].text == table
    assert chunks[0].oversize is True
    assert chunks[0].token_count > 10


def test_chars_overlap_produces_overlap_without_gaps():
    md = "abcdefghij" * 30
    chunks = chunk_markdown(md, strategy="chars", max_chars=80, overlap_chars=20)
    assert len(chunks) > 1
    overlapped = any(
        chunks[i + 1].char_start < chunks[i].char_end
        for i in range(len(chunks) - 1)
    )
    assert overlapped
    report = check_coverage(chunks, len(md))
    assert report["ok"] is True
    assert report["gaps"] == []
    assert report["starts_at_zero"] and report["ends_at_text_length"]
    assert report["overlap_chars"] > 0


def test_token_overlap_produces_overlap_without_gaps():
    md = "\n\n".join("alpha beta gamma delta " * 6 for _ in range(10))
    chunks = chunk_markdown(md, strategy="token", max_tokens=30, overlap_tokens=5)
    assert len(chunks) > 1
    assert any(
        chunks[i + 1].char_start < chunks[i].char_end
        for i in range(len(chunks) - 1)
    )
    assert check_coverage(chunks, len(md))["ok"] is True
    for c in chunks:
        assert c.oversize is False
        assert c.token_count <= 30


def test_chunks_cover_every_char_of_original():
    md = (
        "# 文档\n\n前言。\n\n## 第一节\n\n"
        "第一段内容。\n\n"
        "| a | b |\n| --- | --- |\n| 1 | 2 |\n\n"
        "```python\nprint('hi')\n```\n\n"
        "- 列表项一\n- 列表项二\n\n"
        "## 第二节\n\n结尾。\n"
    )
    chunks = chunk_markdown(md, strategy="heading", max_chars=2000, overlap_chars=0)
    assert "".join(c.text for c in chunks) == md
    assert check_coverage(chunks, len(md))["ok"] is True
    for c in chunks:
        assert md[c.char_start:c.char_end] == c.text


# ---------------------------------------------------------------- id 稳定性

def test_ids_are_stable_across_runs():
    md = "# 标题\n\n## 小节\n\n一些正文。\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n"
    first = chunk_markdown(md, strategy="heading", max_chars=2000, overlap_chars=0)
    second = chunk_markdown(md, strategy="heading", max_chars=2000, overlap_chars=0)
    assert [c.id for c in first] == [c.id for c in second]
    assert len({c.id for c in first}) == len(first)
    for c in first:
        assert len(c.id) == 16


def test_invalid_arguments_raise():
    import pytest
    with pytest.raises(ValueError):
        chunk_markdown("# t\n", strategy="bogus")
    with pytest.raises(ValueError):
        chunk_markdown("# t\n", max_chars=0)
    with pytest.raises(ValueError):
        chunk_markdown("# t\n", strategy="token", max_tokens=0)


# ---------------------------------------------------------------- CLI

def test_cli_missing_file_clean_error_without_traceback(tmp_path):
    proc = _run_script(str(tmp_path / "missing.md"))
    assert proc.returncode == 1
    assert "不存在" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_cli_invalid_utf8_clean_error(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00\x80")
    proc = _run_script(str(bad))
    assert proc.returncode == 1
    assert "UTF-8" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_cli_writes_jsonl_meta_and_source(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(
        "# 文档\n\n## 安装\n\n安装正文。\n\n## 使用\n\n使用正文。\n",
        encoding="utf-8",
    )
    out = tmp_path / "out" / "chunks.jsonl"
    meta_path = tmp_path / "out" / "meta.json"
    proc = _run_script(
        str(md), "-o", str(out), "--meta", str(meta_path),
        "--source", "docs/doc.md", "--max-chars", "2000", "--overlap-chars", "0",
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    rows = [
        json.loads(line)
        for line in out.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == 2
    for row in rows:
        assert {"id", "text", "heading_path", "char_start", "char_end",
                "token_count", "oversize", "source"} <= set(row)
        assert row["source"] == "docs/doc.md"
        assert md.read_text(encoding="utf-8")[row["char_start"]:row["char_end"]] == row["text"]
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["chunk_count"] == 2
    assert meta["total_chars"] == len(md.read_text(encoding="utf-8"))
    assert meta["oversize_count"] == 0
    assert meta["coverage_ok"] is True
    assert meta["coverage"]["no_gaps"] is True


def test_cli_stdout_jsonl_when_no_output_path(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text("## 节\n\n正文。\n", encoding="utf-8")
    proc = _run_script(str(md), "--overlap-chars", "0")
    assert proc.returncode == 0
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["heading_path"] == ["节"]
    assert row["text"] == "## 节\n\n正文。\n"
