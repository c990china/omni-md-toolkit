# -*- coding: utf-8 -*-
"""md 整理工具：toc_md / split_md / merge_md 的目录、拆分、合并与错误处理。"""
import pytest

from conftest import load_script


def write_md(path, text):
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- toc_md

def test_toc_github_slugs_with_chinese_punctuation_space(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(
        tmp_path / "a.md",
        "# 项目简介\n\n"
        "## 1. 安装，与 配置\n\n"
        "### Hello, World!\n\n"
        "### 重复\n\n"
        "### 重复\n",
    )
    assert mod.main([str(md), "--prefix", ""]) == 0
    out = capsys.readouterr().out
    assert "- [项目简介](#项目简介)" in out
    assert "  - [1. 安装，与 配置](#1-安装与-配置)" in out
    assert "    - [Hello, World!](#hello-world)" in out
    assert "    - [重复](#重复)" in out
    assert "    - [重复](#重复-1)" in out


def test_toc_depth_limits_levels(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(tmp_path / "a.md", "# H1\n\n## H2\n\n### H3\n")
    assert mod.main([str(md), "--depth", "2", "--prefix", ""]) == 0
    out = capsys.readouterr().out
    assert "[H1](#h1)" in out and "[H2](#h2)" in out
    assert "H3" not in out


def test_toc_ordered_and_default_heading(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(tmp_path / "a.md", "# H1\n\n## H2\n")
    assert mod.main([str(md), "--ordered"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# 目录\n\n")
    assert "1. [H1](#h1)" in out
    assert "  1. [H2](#h2)" in out


def test_toc_ignores_headings_in_code_fence(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(
        tmp_path / "a.md",
        "# 真标题\n\n```md\n# 假标题\n```\n\n~~~\n## 另一个假标题\n~~~\n",
    )
    assert mod.main([str(md), "--prefix", ""]) == 0
    out = capsys.readouterr().out
    assert "[真标题](#真标题)" in out
    assert "假标题" not in out


def test_toc_missing_and_empty_input(tmp_path, capsys):
    mod = load_script("toc_md")
    assert mod.main([str(tmp_path / "missing.md")]) == 1
    assert "找不到输入文件" in capsys.readouterr().err

    empty = write_md(tmp_path / "empty.md", "")
    assert mod.main([str(empty)]) == 1
    assert "输入文件为空" in capsys.readouterr().err


def test_toc_no_headings_errors(tmp_path, capsys):
    mod = load_script("toc_md")
    md = write_md(tmp_path / "plain.md", "只有正文，没有标题。\n")
    assert mod.main([str(md)]) == 1
    assert "未找到" in capsys.readouterr().err


# ---------------------------------------------------------------- split_md

SPLIT_SAMPLE = (
    "# 总标题\n\n"
    "前言正文。\n\n"
    "## 第一节\n\n"
    "内容一。\n\n"
    "```python\n"
    "# 代码里的假标题\n"
    "print(1)\n"
    "```\n\n"
    "## 第二节\n\n"
    "| # | 列 |\n"
    "|---|---|\n"
    "| a | b |\n\n"
    "### 子节\n\n"
    "尾部。\n"
)


def test_split_by_h2_files_front_and_fence(tmp_path, capsys):
    mod = load_script("split_md")
    src = write_md(tmp_path / "doc.md", SPLIT_SAMPLE)
    out_dir = tmp_path / "out"
    assert mod.main([str(src), "--dir", str(out_dir)]) == 0
    names = {p.name for p in out_dir.iterdir()}
    assert names == {"_front.md", "第一节.md", "第二节.md"}

    front = (out_dir / "_front.md").read_text(encoding="utf-8")
    assert "# 总标题" in front and "前言正文。" in front
    assert "## 第一节" not in front

    sec1 = (out_dir / "第一节.md").read_text(encoding="utf-8")
    assert "## 第一节" in sec1
    assert "# 代码里的假标题" in sec1
    assert "## 第二节" not in sec1

    sec2 = (out_dir / "第二节.md").read_text(encoding="utf-8")
    assert "## 第二节" in sec2 and "### 子节" in sec2
    assert "| # | 列 |" in sec2


def test_split_index_lists_files(tmp_path):
    mod = load_script("split_md")
    src = write_md(tmp_path / "doc.md", SPLIT_SAMPLE)
    out_dir = tmp_path / "out"
    assert mod.main([str(src), "--dir", str(out_dir), "--index"]) == 0
    index = (out_dir / "index.md").read_text(encoding="utf-8")
    assert "- [前置部分](_front.md)" in index
    assert "- [第一节](第一节.md)" in index
    assert "- [第二节](第二节.md)" in index


def test_split_by_h3_and_duplicate_titles(tmp_path, capsys):
    mod = load_script("split_md")
    md = write_md(tmp_path / "a.md", "## 同名\n\nA\n\n## 同名\n\nB\n\n## 别的\n\nC\n")
    out_dir = tmp_path / "out"
    assert mod.main([str(md), "--dir", str(out_dir), "--by", "h3"]) == 1
    assert "未找到 h3 标题" in capsys.readouterr().err
    assert mod.main([str(md), "--dir", str(out_dir), "--by", "##"]) == 0
    names = {p.name for p in out_dir.iterdir()}
    assert names == {"同名.md", "同名-1.md", "别的.md"}
    assert (out_dir / "同名.md").read_text(encoding="utf-8").strip().endswith("A")
    assert (out_dir / "同名-1.md").read_text(encoding="utf-8").strip().endswith("B")


def test_split_does_not_overwrite_without_flag(tmp_path):
    mod = load_script("split_md")
    src = write_md(tmp_path / "doc.md", SPLIT_SAMPLE)
    out_dir = tmp_path / "out"
    assert mod.main([str(src), "--dir", str(out_dir)]) == 0
    target = out_dir / "第一节.md"
    target.write_text("KEEP\n", encoding="utf-8")

    assert mod.main([str(src), "--dir", str(out_dir)]) == 1
    assert target.read_text(encoding="utf-8") == "KEEP\n"
    assert mod.main([str(src), "--dir", str(out_dir), "--overwrite"]) == 0
    assert "## 第一节" in target.read_text(encoding="utf-8")


def test_split_missing_empty_and_bad_by(tmp_path, capsys):
    mod = load_script("split_md")
    assert mod.main([str(tmp_path / "missing.md"), "--dir", str(tmp_path / "o")]) == 1
    assert "找不到输入文件" in capsys.readouterr().err

    empty = write_md(tmp_path / "empty.md", "   \n")
    assert mod.main([str(empty), "--dir", str(tmp_path / "o")]) == 1
    assert "输入文件为空" in capsys.readouterr().err

    md = write_md(tmp_path / "a.md", "## A\n")
    assert mod.main([str(md), "--dir", str(tmp_path / "o"), "--by", "h9"]) == 1
    assert "--by" in capsys.readouterr().err


# ---------------------------------------------------------------- merge_md

def test_merge_order_and_blank_line_separator(tmp_path):
    mod = load_script("merge_md")
    a = write_md(tmp_path / "a.md", "# A\n\nA body\n")
    b = write_md(tmp_path / "b.md", "# B\n\nB body\n")
    out = tmp_path / "merged.md"
    assert mod.main([str(b), str(a), "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == "# B\n\nB body\n\n# A\n\nA body\n"


def test_merge_toc_and_title(tmp_path):
    mod = load_script("merge_md")
    a = write_md(tmp_path / "a.md", "# A\n\nA body\n")
    b = write_md(tmp_path / "b.md", "# B\n\nB body\n")
    out = tmp_path / "merged.md"
    assert mod.main([str(a), str(b), "--toc", "--title", "合集", "-o", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# 合集\n\n")
    assert "合并自 2 个 Markdown 文件" in text
    assert "- [A](#a)" in text and "- [B](#b)" in text
    assert text.index("- [A](#a)") < text.index("# A\n\nA body")
    assert text.index("- [B](#b)") < text.index("# B\n\nB body")


def test_merge_toc_only_and_empty_title(tmp_path, capsys):
    mod = load_script("merge_md")
    a = write_md(tmp_path / "a.md", "## 甲\n\n内容\n")
    b = write_md(tmp_path / "b.md", "### 乙\n\n内容\n")
    assert mod.main([str(a), str(b), "--toc"]) == 0
    out = capsys.readouterr().out
    assert "- [甲](#甲)" in out and "  - [乙](#乙)" in out
    assert out.index("[甲]") < out.index("内容")

    assert mod.main([str(a), str(b), "--title", "  "]) == 1
    assert "--title 不能为空" in capsys.readouterr().err


def test_merge_missing_and_empty_input(tmp_path, capsys):
    mod = load_script("merge_md")
    ok = write_md(tmp_path / "ok.md", "# OK\n")
    assert mod.main([str(ok), str(tmp_path / "missing.md")]) == 1
    assert "找不到输入文件" in capsys.readouterr().err

    empty = write_md(tmp_path / "empty.md", "\n")
    assert mod.main([str(ok), str(empty)]) == 1
    assert "输入文件为空" in capsys.readouterr().err


@pytest.mark.parametrize("script", ["toc_md", "split_md", "merge_md"])
def test_scripts_have_help(script, capsys):
    mod = load_script(script)
    with pytest.raises(SystemExit) as exc:
        mod.main(["--help"])
    assert exc.value.code == 0
    assert "usage:" in capsys.readouterr().out
