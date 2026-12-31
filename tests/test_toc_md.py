# -*- coding: utf-8 -*-
"""toc_md 增强：锚点清理、--links、--insert/--write、--check/--strict、--json 与边界。"""
import json

from conftest import load_script


def write_md(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_slug_strips_inline_code_link_emphasis(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(
        tmp_path / "a.md",
        "# `toc_md` 与 [链接](https://example.com) 和 **加粗**\n\n"
        "## _斜体_ 标题\n\n"
        "## 重复\n\n"
        "## 重复\n",
    )
    assert mod.main([str(md), "--prefix", ""]) == 0
    out = capsys.readouterr().out
    assert "[`toc_md` 与 [链接](https://example.com) 和 **加粗**](#toc_md-与-链接-和-加粗)" in out
    assert "[_斜体_ 标题](#斜体-标题)" in out
    assert "[重复](#重复)" in out and "[重复](#重复-1)" in out


def test_links_flag_and_depth_keep_old_behavior(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(tmp_path / "a.md", "# H1\n\n## H2\n\n### H3\n")
    assert mod.main([str(md), "--links", "--depth", "2", "--ordered", "--prefix", ""]) == 0
    out = capsys.readouterr().out
    assert "1. [H1](#h1)" in out
    assert "  1. [H2](#h2)" in out
    assert "H3" not in out


def test_insert_first_time_then_replace_markers(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(tmp_path / "a.md", "# 标题\n\n正文\n\n## 小节\n\n内容\n")
    assert mod.main([str(md), "--insert"]) == 0
    first = md.read_text(encoding="utf-8")
    assert first.startswith("# 标题\n\n<!-- toc -->\n")
    assert "- [标题](#标题)" in first and "  - [小节](#小节)" in first
    assert "<!-- /toc -->" in first
    assert first.index("<!-- /toc -->") < first.index("正文")
    assert mod.main([str(md), "--write"]) == 0
    assert md.read_text(encoding="utf-8") == first

    md.write_text(
        "# 新标题\n\n<!-- toc -->\n- 旧目录\n<!-- /toc -->\n\n正文\n",
        encoding="utf-8",
    )
    assert mod.main([str(md), "--insert", "--prefix", ""]) == 0
    updated = md.read_text(encoding="utf-8")
    assert "- 旧目录" not in updated
    assert "- [新标题](#新标题)" in updated
    assert updated.count("<!-- toc -->") == 1
    assert "正文" in updated


def test_links_injected_block_does_not_duplicate_heading(tmp_path):
    mod = load_script("toc_md")
    md = write_md(tmp_path / "a.md", "# A\n\n## B\n")
    assert mod.main([str(md), "--insert"]) == 0
    once = md.read_text(encoding="utf-8")
    assert mod.main([str(md), "--insert"]) == 0
    assert md.read_text(encoding="utf-8") == once
    assert "目录](#目录)" not in once


def test_check_hit_and_missing_strict(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(
        tmp_path / "a.md",
        "# 引言\n\n## 安装\n\n"
        "[安装](#安装) 与 [坏的](#不存在的锚点)\n\n"
        "```md\n[假链接](#也不存在)\n```\n",
    )
    assert mod.main([str(md), "--check"]) == 0
    out = capsys.readouterr().out
    assert "缺失锚点 1 个" in out
    assert "#不存在的锚点" in out
    assert "也不存在" not in out

    assert mod.main([str(md), "--check", "--strict"]) == 1

    ok = write_md(tmp_path / "ok.md", "# 引言\n\n[引言](#引言)\n")
    assert mod.main([str(ok), "--check", "--strict"]) == 0
    assert "通过" in capsys.readouterr().out


def test_check_reports_duplicate_heading_anchor(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(tmp_path / "a.md", "# 重复\n\n## 重复\n\n[二](#重复-1)\n")
    assert mod.main([str(md), "--check", "--strict"]) == 0
    assert "通过" in capsys.readouterr().out


def test_json_structure_with_missing(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(tmp_path / "a.md", "# 标题\n\n[坏](#缺失)\n\n## 小节\n")
    assert mod.main([str(md), "--json", "--prefix", ""]) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"toc", "anchors", "missing"}
    assert data["toc"] == ["- [标题](#标题)", "  - [小节](#小节)"]
    assert data["anchors"] == ["标题", "小节"]
    assert data["missing"] == ["缺失"]


def test_fenced_hash_and_inline_code_link_ignored(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(
        tmp_path / "a.md",
        "# 真标题\n\n```md\n# 假标题\n[假](#假标题)\n```\n\n~~~\n## 另一个假标题\n~~~\n",
    )
    assert mod.main([str(md), "--prefix", ""]) == 0
    out = capsys.readouterr().out
    assert "[真标题](#真标题)" in out
    assert "假标题" not in out
    capsys.readouterr()
    assert mod.main([str(md), "--check", "--strict"]) == 0


def test_boundaries_empty_no_heading_and_only_fence(tmp_path, capsys):
    mod = load_script("toc_md")
    empty = write_md(tmp_path / "empty.md", "")
    assert mod.main([str(empty), "--json"]) == 1
    assert "输入文件为空" in capsys.readouterr().err

    plain = write_md(tmp_path / "plain.md", "只有正文。\n")
    assert mod.main([str(plain)]) == 1
    assert "未找到" in capsys.readouterr().err
    capsys.readouterr()
    assert mod.main([str(plain), "--check", "--strict"]) == 0

    fence_only = write_md(tmp_path / "fence.md", "```\n# 不算标题\n```\n")
    assert mod.main([str(fence_only)]) == 1
    assert "未找到" in capsys.readouterr().err


def test_json_insert_writes_back(tmp_path, capsys):
    """回归 #55：--insert --json 应同时写回文件，并在 JSON 中报告 inserted。"""
    mod = load_script("toc_md")
    f = tmp_path / "a.md"
    f.write_text("# 标题一\n\n正文。\n\n## 小节二\n", encoding="utf-8")
    rc = mod.main([str(f), "--insert", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data.get("inserted") is True
    assert "<!-- toc -->" in f.read_text(encoding="utf-8")
