# -*- coding: utf-8 -*-
"""AsciiDoc / Org-mode -> Markdown 转换器测试：语法覆盖 + 边界 + CLI 端到端。"""
import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_script(name, argv):
    mod = load_script(name)
    return mod.main(list(argv))


def run_cli(*args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    code = ("import sys; sys.path.insert(0, %r); "
            "from omni_md_toolkit import cli; sys.exit(cli.main(sys.argv[1:]))"
            % str(REPO_ROOT / "src"))
    r = subprocess.run([sys.executable, "-c", code, *args],
                       capture_output=True, cwd=REPO_ROOT, env=env, check=False)
    r.out = r.stdout.decode("utf-8", "replace")
    r.err = r.stderr.decode("utf-8", "replace")
    return r


# ================================================================ AsciiDoc

ADOC_FULL = """= 文档标题
:toc:
// 这是注释

== 第一节

第一段文字，含 *粗体*、_斜体_、`代码` 与 +字面+。

* 项目一
** 子项目
* 项目二

. 第一步
. 第二步
.. 子步骤

[source,python]
----
print("hi")
x = 1
----

参见 https://example.com[示例链接]。

image::diagram.png[架构图]

|===
| 名称 | 数量
| 苹果 | 3
| 香蕉 | 5
|===

____
引用第一行
引用第二行
____
"""


def test_adoc_full_syntax(tmp_path):
    src = tmp_path / "doc.adoc"
    src.write_text(ADOC_FULL, encoding="utf-8")
    out = tmp_path / "doc.md"
    assert run_script("adoc_to_md", [str(src), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "# 文档标题" in md
    assert "## 第一节" in md
    assert ":toc:" not in md and "这是注释" not in md
    assert "**粗体**" in md and "*斜体*" in md and "`代码`" in md and "`字面`" in md
    assert "- 项目一" in md and "  - 子项目" in md and "- 项目二" in md
    assert "1. 第一步" in md and "2. 第二步" in md and "  1. 子步骤" in md
    assert "```python\nprint(\"hi\")\nx = 1\n```" in md
    assert "[示例链接](https://example.com)" in md
    assert "![架构图](diagram.png)" in md
    assert "| 名称 | 数量 |" in md and "| --- | --- |" in md
    assert "| 苹果 | 3 |" in md and "| 香蕉 | 5 |" in md
    assert "> 引用第一行" in md and "> 引用第二行" in md


def test_adoc_heading_levels_and_inline_image():
    mod = load_script("adoc_to_md")
    md = mod.convert("= H1\n== H2\n=== H3\n\n行内 image:pic.png[图]\n")
    assert "# H1" in md and "## H2" in md and "### H3" in md
    assert "![图](pic.png)" in md


def test_adoc_paragraph_lines_joined_without_loss():
    mod = load_script("adoc_to_md")
    md = mod.convert("第一行。\n第二行。\n")
    assert "第一行。" in md and "第二行。" in md


def test_adoc_empty_file():
    mod = load_script("adoc_to_md")
    assert mod.convert("") == ""
    assert mod.convert("\n\n") == ""


def test_adoc_unclosed_code_and_quote():
    mod = load_script("adoc_to_md")
    md = mod.convert("[source,python]\n----\nx = 1\n")
    assert "```python" in md and "x = 1" in md
    md2 = mod.convert("____\n引用未闭合\n")
    assert "> 引用未闭合" in md2
    md3 = mod.convert("|===\n| a | b\n")
    assert "| a | b |" in md3


def test_adoc_malformed_table_and_short_rows():
    mod = load_script("adoc_to_md")
    md = mod.convert("|===\n| a | b | c\n| 1\n|===\n")
    assert "| a | b | c |" in md
    assert "| 1 |  |  |" in md


def test_adoc_gbk_fallback(tmp_path):
    src = tmp_path / "gbk.adoc"
    src.write_bytes("== 中文标题\n\n正文内容。\n".encode("gbk"))
    out = tmp_path / "gbk.md"
    assert run_script("adoc_to_md", [str(src), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "## 中文标题" in md and "正文内容。" in md


def test_adoc_cli_stdout_and_json(tmp_path):
    src = tmp_path / "doc.adoc"
    src.write_text("= 标题\n\n正文\n", encoding="utf-8")
    r = run_cli("adoc_to_md", str(src))
    assert r.returncode == 0
    assert r.out.startswith("# 标题")

    r = run_cli("adoc_to_md", str(src), "--json")
    assert r.returncode == 0
    payload = json.loads(r.out)
    assert payload["markdown"].startswith("# 标题")
    assert payload["meta"] == {}


def test_adoc_cli_missing_file_clean_error(tmp_path):
    r = run_cli("adoc_to_md", str(tmp_path / "missing.adoc"))
    assert r.returncode == 1
    assert "文件不存在" in r.err and "Traceback" not in r.err


# ================================================================ Org-mode

ORG_FULL = """#+TITLE: 我的笔记
#+AUTHOR: 张三
#+DATE: 2026-01-02

* 一级标题
** 二级标题
*** 三级标题

正文含 *粗体*、/斜体/、~代码~ 与 =等宽=。

- 项目一
  - 嵌套项目
+ 项目二

1. 第一步
2. 第二步

#+BEGIN_SRC python
print("hi")
#+END_SRC

参见 [[https://example.com][示例链接]] 与 [[file:img.png]]。

#+BEGIN_QUOTE
引用内容
#+END_QUOTE

#+BEGIN_EXAMPLE
示例文本
#+END_EXAMPLE

| 名称 | 数量 |
|------+------|
| 苹果 | 3 |
"""


def test_org_full_syntax(tmp_path):
    src = tmp_path / "note.org"
    src.write_text(ORG_FULL, encoding="utf-8")
    out = tmp_path / "note.md"
    assert run_script("org_to_md", [str(src), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert md.startswith("---\ntitle: \"我的笔记\"\nauthor: \"张三\"\ndate: \"2026-01-02\"\n---")
    assert "# 一级标题" in md
    assert "## 二级标题" in md
    assert "### 三级标题" in md
    assert "**粗体**" in md and "*斜体*" in md and "`代码`" in md and "`等宽`" in md
    assert "- 项目一" in md and "  - 嵌套项目" in md and "- 项目二" in md
    assert "1. 第一步" in md and "2. 第二步" in md
    assert "```python\nprint(\"hi\")\n```" in md
    assert "[示例链接](https://example.com)" in md
    assert "![img.png](img.png)" in md
    assert "> 引用内容" in md
    assert "```text\n示例文本\n```" in md
    assert "| 名称 | 数量 |" in md and "| --- | --- |" in md and "| 苹果 | 3 |" in md


def test_org_heading_capped_at_six():
    mod = load_script("org_to_md")
    md, _ = mod.convert("* H1\n" + "******* H7\n", frontmatter=False)
    assert "# H1" in md and "###### H7" in md and "####### H7" not in md


def test_org_image_with_description_and_no_frontmatter():
    mod = load_script("org_to_md")
    md, meta = mod.convert(
        "#+TITLE: T\n\n[[file:pic.png][图示]]\n", frontmatter=False)
    assert meta == {"title": "T"}
    assert "![" in md and "](" in md and "pic.png" in md
    assert not md.startswith("---")


def test_org_empty_file():
    mod = load_script("org_to_md")
    md, meta = mod.convert("")
    assert md == "" and meta == {}


def test_org_unclosed_blocks_and_malformed_table():
    mod = load_script("org_to_md")
    md, _ = mod.convert("#+BEGIN_SRC js\nconst a = 1;\n", frontmatter=False)
    assert "```js" in md and "const a = 1;" in md
    md2, _ = mod.convert("#+BEGIN_QUOTE\n未闭合引用\n", frontmatter=False)
    assert "> 未闭合引用" in md2
    md3, _ = mod.convert("| a | b |\n| 1 |\n", frontmatter=False)
    assert "| a | b |" in md3 and "| 1 |  |" in md3


def test_org_gbk_fallback(tmp_path):
    src = tmp_path / "gbk.org"
    src.write_bytes("* 中文标题\n\n正文内容。\n".encode("gbk"))
    out = tmp_path / "gbk.md"
    assert run_script("org_to_md", [str(src), "-o", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "# 中文标题" in md and "正文内容。" in md


def test_org_cli_stdout_json_and_no_frontmatter(tmp_path):
    src = tmp_path / "note.org"
    src.write_text("#+TITLE: 标题\n\n* 小节\n\n正文\n", encoding="utf-8")
    r = run_cli("org_to_md", str(src))
    assert r.returncode == 0
    assert "title:" in r.out and "# 小节" in r.out

    r = run_cli("org_to_md", str(src), "--no-frontmatter")
    assert r.returncode == 0
    assert "title:" not in r.out and "# 小节" in r.out

    r = run_cli("org_to_md", str(src), "--json")
    assert r.returncode == 0
    payload = json.loads(r.out)
    assert payload["meta"]["title"] == "标题"
    assert "# 小节" in payload["markdown"]


def test_org_cli_missing_file_clean_error(tmp_path):
    r = run_cli("org_to_md", str(tmp_path / "missing.org"))
    assert r.returncode == 1
    assert "文件不存在" in r.err and "Traceback" not in r.err
