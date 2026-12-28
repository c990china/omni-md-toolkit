# -*- coding: utf-8 -*-
"""Markdown → JSONL 记录导出（scripts/jsonl_export.py，jsonl 子命令）测试。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "jsonl_export.py"
FRONTMATTER = REPO_ROOT / "scripts" / "frontmatter.py"


def run_script(*args):
    r = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    r.out = r.stdout
    r.err = r.stderr
    return r


def parse_jsonl(text):
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def write_md(path, text):
    """按 LF 原样写盘，避免 Windows 文本模式把 \n 转成 \r\n 影响行号断言。"""
    path.write_bytes(text.encode("utf-8"))
    return path


# ---------------------------------------------------------------- 标题切分与字段

def test_split_h2_records_fields_and_line_numbers(tmp_path):
    md = tmp_path / "doc.md"
    write_md(md,         "# 手册\n\n导语\n\n## 安装\n\n安装正文。\n\n## 使用\n\n用法正文。\n")
    r = run_script(str(md))
    assert r.returncode == 0, r.err
    rows = parse_jsonl(r.out)
    assert len(rows) == 2
    assert set(rows[0]) == {
        "id", "path", "heading", "heading_path", "level", "text", "line_start", "line_end",
    }
    assert rows[0]["id"] == "%s#安装" % md
    assert rows[0]["heading"] == "安装"
    assert rows[0]["heading_path"] == ["手册", "安装"]
    assert rows[0]["level"] == 2
    assert "导语" in rows[0]["text"] and "安装正文" in rows[0]["text"]
    assert rows[0]["line_start"] == 1
    assert rows[1]["id"] == "%s#使用" % md
    assert rows[1]["heading"] == "使用"
    assert rows[1]["heading_path"] == ["手册", "使用"]
    assert rows[1]["line_start"] == 9
    assert rows[1]["line_end"] == 11


def test_split_h1_and_h3_levels(tmp_path):
    md = tmp_path / "levels.md"
    write_md(md, "# 一\n\n甲\n\n## 子\n\n乙\n\n# 二\n\n丙\n")
    r = run_script(str(md), "--split", "h1")
    assert r.returncode == 0, r.err
    rows = parse_jsonl(r.out)
    assert [row["heading"] for row in rows] == ["一", "二"]
    assert [row["level"] for row in rows] == [1, 1]
    assert rows[0]["heading_path"] == ["一"]
    assert rows[1]["heading_path"] == ["二"]

    md3 = tmp_path / "h3.md"
    write_md(md3, "# 书\n\n## 章\n\n前言\n\n### 节一\n\n甲\n\n### 节二\n\n乙\n")
    r = run_script(str(md3), "--split", "h3")
    assert r.returncode == 0, r.err
    rows = parse_jsonl(r.out)
    assert [row["heading"] for row in rows] == ["节一", "节二"]
    assert [row["level"] for row in rows] == [3, 3]
    assert rows[0]["heading_path"] == ["书", "章", "节一"]


def test_code_fence_hash_is_not_a_heading(tmp_path):
    md = tmp_path / "code.md"
    write_md(md,         "## 前\n\n```python\n## 不是标题\n# 也不是\n```\n\n正文\n\n## 后\n\n尾\n")
    r = run_script(str(md))
    assert r.returncode == 0, r.err
    rows = parse_jsonl(r.out)
    assert [row["heading"] for row in rows] == ["前", "后"]
    assert "## 不是标题" in rows[0]["text"]
    assert "# 也不是" in rows[0]["text"]


# ---------------------------------------------------------------- max-chars / min-chars

def test_max_chars_splits_long_section_by_paragraph_keeping_code_intact(tmp_path):
    para_a = "甲段落" * 30 + "。"
    para_b = "乙段落" * 30 + "。"
    fence = "```text\n" + "\n".join("line_%d = %d" % (i, i) for i in range(12)) + "\n```"
    md = tmp_path / "long.md"
    write_md(md,         "## 长节\n\n%s\n\n%s\n\n%s\n\n结尾段落。\n" % (para_a, para_b, fence))
    r = run_script(str(md), "--max-chars", "120")
    assert r.returncode == 0, r.err
    rows = parse_jsonl(r.out)
    assert len(rows) >= 3
    assert all(row["heading"] == "长节" for row in rows)
    assert len({row["id"] for row in rows}) == len(rows)
    assert rows[0]["id"] == "%s#长节" % md
    assert rows[1]["id"] == "%s#长节-1" % md
    fence_rows = [row for row in rows if "```text" in row["text"]]
    assert len(fence_rows) == 1
    assert fence in fence_rows[0]["text"]
    assert all("line_0 = 0" not in row["text"] or fence in row["text"] for row in rows)


def test_min_chars_filters_empty_and_short_sections(tmp_path):
    md = tmp_path / "short.md"
    write_md(md,         "## A\n\nhi\n\n## B\n\n这是一段足够长的正文内容。\n")
    out = tmp_path / "records.jsonl"
    r = run_script(str(md), "--min-chars", "10", "--json", "-o", str(out))
    assert r.returncode == 0, r.err
    rows = parse_jsonl(out.read_text(encoding="utf-8"))
    assert [row["heading"] for row in rows] == ["B"]
    stats = json.loads(r.out)
    assert stats == {"files": 1, "records": 1, "skipped": 1}


# ---------------------------------------------------------------- 边界与 id 稳定

def test_duplicate_headings_and_id_stability(tmp_path):
    md = tmp_path / "dup.md"
    write_md(md,         "## 重复\n\na\n\n## 重复\n\nb\n\n## Hello, 世界!\n\nc\n")
    first = run_script(str(md))
    second = run_script(str(md))
    assert first.returncode == 0 and second.returncode == 0
    assert first.out == second.out
    rows = parse_jsonl(first.out)
    assert [row["id"] for row in rows] == [
        "%s#重复" % md,
        "%s#重复-1" % md,
        "%s#hello-世界" % md,
    ]
    assert rows[2]["heading"] == "Hello, 世界!"


def test_no_heading_file_emits_single_record(tmp_path):
    md = tmp_path / "plain.md"
    write_md(md, "只有正文。\n第二行。\n")
    r = run_script(str(md))
    assert r.returncode == 0, r.err
    rows = parse_jsonl(r.out)
    assert len(rows) == 1
    assert rows[0]["heading"] == ""
    assert rows[0]["heading_path"] == []
    assert rows[0]["level"] == 0
    assert rows[0]["id"] == "%s#" % md
    assert rows[0]["line_start"] == 1
    assert rows[0]["line_end"] == 2


def test_empty_and_whitespace_files_are_skipped(tmp_path):
    mod = load_script("jsonl_export")
    assert mod.build_records("", "empty.md") == ([], 1)
    assert mod.build_records("   \n\n\t\n", "blank.md") == ([], 1)

    empty = tmp_path / "empty.md"
    write_md(empty, "")
    out = tmp_path / "out.jsonl"
    r = run_script(str(empty), "--json", "-o", str(out))
    assert r.returncode == 0, r.err
    assert out.read_text(encoding="utf-8") == ""
    assert json.loads(r.out) == {"files": 1, "records": 0, "skipped": 1}


def test_crlf_line_numbers(tmp_path):
    md = tmp_path / "crlf.md"
    md.write_bytes(b"## A\r\n\r\nline1\r\n\r\n## B\r\n\r\nline2\r\n")
    r = run_script(str(md))
    assert r.returncode == 0, r.err
    rows = parse_jsonl(r.out)
    assert [row["heading"] for row in rows] == ["A", "B"]
    assert [row["line_start"] for row in rows] == [1, 5]
    assert "line1" in rows[0]["text"]
    assert "line2" in rows[1]["text"]


# ---------------------------------------------------------------- 目录 / --json

def test_dir_recursive_and_json_stats(tmp_path):
    root = tmp_path / "docs"
    (root / "sub").mkdir(parents=True)
    (root / "a.md").write_text("## A\n\n甲\n", encoding="utf-8")
    (root / "sub" / "b.md").write_text("## B\n\n乙\n", encoding="utf-8")
    out = tmp_path / "out.jsonl"
    r = run_script("--dir", str(root), "--recursive", "--json", "-o", str(out))
    assert r.returncode == 0, r.err
    stats = json.loads(r.out)
    assert set(stats) == {"files", "records", "skipped"}
    assert stats == {"files": 2, "records": 2, "skipped": 0}
    rows = parse_jsonl(out.read_text(encoding="utf-8"))
    assert [row["path"] for row in rows] == ["a.md", "sub/b.md"]
    assert [row["id"] for row in rows] == ["a.md#a", "sub/b.md#b"]

    out2 = tmp_path / "out2.jsonl"
    r2 = run_script("--dir", str(root), "--json", "-o", str(out2))
    assert r2.returncode == 0, r2.err
    assert json.loads(r2.out)["files"] == 1
    assert [row["path"] for row in parse_jsonl(out2.read_text(encoding="utf-8"))] == ["a.md"]


# ---------------------------------------------------------------- frontmatter（依赖 w40）

def test_include_frontmatter_missing_dependency_clean_error(tmp_path, monkeypatch, capsys):
    mod = load_script("jsonl_export")
    scripts_tmp = tmp_path / "scripts"
    scripts_tmp.mkdir()
    shutil.copy(REPO_ROOT / "scripts" / "toc_md.py", scripts_tmp / "toc_md.py")
    monkeypatch.setattr(mod, "HERE", str(scripts_tmp))
    md = tmp_path / "a.md"
    write_md(md, "## A\n\n正文\n")
    rc = mod.main([str(md), "--include-frontmatter"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "frontmatter.py" in captured.err
    assert "Traceback" not in captured.err


def test_include_frontmatter_meta_merged_into_every_record(tmp_path):
    if not FRONTMATTER.is_file():
        pytest.skip("依赖 w40 scripts/frontmatter.py 尚未合并")
    md = tmp_path / "fm.md"
    write_md(md,         "---\ntitle: 示例\ntags: [a, b]\n---\n\n## 节一\n\n甲\n\n## 节二\n\n乙\n")
    r = run_script(str(md), "--include-frontmatter")
    assert r.returncode == 0, r.err
    rows = parse_jsonl(r.out)
    assert len(rows) == 2
    for row in rows:
        assert row["meta"] == {"title": "示例", "tags": ["a", "b"]}
    r_plain = run_script(str(md))
    assert r_plain.returncode == 0
    assert all("meta" not in row for row in parse_jsonl(r_plain.out))


# ---------------------------------------------------------------- 干净报错

def test_missing_file_and_bad_utf8_clean_error(tmp_path):
    r = run_script(str(tmp_path / "missing.md"))
    assert r.returncode == 1
    assert "不存在" in r.err and "Traceback" not in r.err

    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00broken")
    r = run_script(str(bad))
    assert r.returncode == 1
    assert "UTF-8" in r.err and "Traceback" not in r.err


def test_json_requires_output_file(tmp_path):
    md = tmp_path / "a.md"
    write_md(md, "## A\n\n正文\n")
    r = run_script(str(md), "--json")
    assert r.returncode == 1
    assert "-o" in r.err and "Traceback" not in r.err
