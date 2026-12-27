# -*- coding: utf-8 -*-
"""md2html：Markdown -> 自包含 HTML 的渲染与 CLI 边界测试。"""
import base64
from pathlib import Path

from conftest import load_script

mod = load_script("md2html")


def _write(tmp_path, name, text, encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding) if isinstance(text, str) else text)
    return p


def test_renders_core_blocks_and_inline(tmp_path):
    md = (
        "# 文档标题\n\n"
        "段落含 **粗体**、*斜体* 与 `code`。\n\n"
        "## 第一节\n\n"
        "### 小节\n\n"
        "- 项一\n  - 子项\n- 项二\n\n"
        "1. 第一\n2. 第二\n\n"
        "> 引用内容\n\n"
        "---\n\n"
        "```python\nprint('<hi>')\n```\n\n"
        "[链接](https://example.com/a?x=1&y=2)\n\n"
        "![示意图](img/pic.png)\n"
    )
    html = mod.render_document(md, base_dir=str(tmp_path))
    assert '<meta charset="utf-8">' in html
    assert '<h1 id="文档标题">文档标题</h1>' in html
    assert '<h2 id="第一节">第一节</h2>' in html and '<h3 id="小节">小节</h3>' in html
    assert '<strong>粗体</strong>' in html
    assert "<em>斜体</em>" in html
    assert "<code>code</code>" in html
    assert "<ul>" in html and "<li>项一" in html and "<li>子项</li>" in html
    assert "<ol>" in html and "<li>第一</li>" in html
    assert "<blockquote>" in html and "引用内容" in html
    assert "<hr>" in html
    assert '<pre><code class="language-python">' in html
    assert "&lt;hi&gt;" in html
    assert 'href="https://example.com/a?x=1&amp;y=2"' in html
    assert '<img src="img/pic.png" alt="示意图">' in html


def test_renders_gfm_table(tmp_path):
    md = (
        "| 姓名 | 成绩 | 备注 |\n"
        "| :--- | ---: | :---: |\n"
        "| 张三 | 95 | 优秀 |\n"
        "| 李四 | 88 | 良好 |\n"
    )
    html = mod.render_document(md, base_dir=str(tmp_path), toc=False)
    assert "<table>" in html and "<thead>" in html and "<tbody>" in html
    assert "<th" in html and "姓名" in html and "成绩" in html
    assert 'text-align:right' in html and 'text-align:center' in html
    assert "<td" in html and "张三" in html and "李四" in html


def test_toc_generated_and_can_disable(tmp_path):
    md = "# 标题\n\n## 第一章\n\n正文\n\n### 1.1 背景\n\n正文\n\n#### 不入目录\n"
    html = mod.render_document(md, base_dir=str(tmp_path), toc=True)
    assert '<nav class="toc">' in html
    assert 'href="#第一章"' in html
    assert 'href="#11-背景"' in html
    assert "不入目录" not in html.split('<nav class="toc">')[1].split("</nav>")[0]

    html_no = mod.render_document(md, base_dir=str(tmp_path), toc=False)
    assert 'class="toc"' not in html_no


def test_embed_images_produces_data_uri(tmp_path):
    img_dir = tmp_path / "img"
    img_dir.mkdir()
    raw = b"\x89PNG\r\n\x1a\nfake-png-bytes"
    (img_dir / "a.png").write_bytes(raw)
    md = "![图](img/a.png)\n"

    plain = mod.render_document(md, base_dir=str(tmp_path), toc=False)
    assert '<img src="img/a.png" alt="图">' in plain
    assert "data:image/png;base64," not in plain

    embedded = mod.render_document(
        md, base_dir=str(tmp_path), toc=False, embed_images=True)
    expected = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
    assert expected in embedded and 'alt="图"' in embedded


def test_html_escaping_prevents_injection(tmp_path):
    md = (
        "正文 <script>alert(1)</script> & \"引号\"\n\n"
        "```html\n<script>x</script>\n```\n\n"
        "**a<b** 与 [x](https://e.com/?q=<v>)\n"
    )
    html = mod.render_document(md, base_dir=str(tmp_path), toc=False)
    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&amp;" in html and "引号" in html
    assert "a&lt;b" in html
    assert "&lt;v&gt;" in html


def test_title_and_extra_css(tmp_path):
    css = tmp_path / "extra.css"
    css.write_text("body { color: red; }", encoding="utf-8")
    md = _write(tmp_path, "doc.md", "## 节\n\n正文\n")
    out = mod.convert_file(str(md), title="自定义标题", css_path=str(css), toc=False)
    html = Path(out).read_text(encoding="utf-8")
    assert "<title>自定义标题</title>" in html
    assert "body { color: red; }" in html
    assert Path(out).name == "doc.html"


def test_duplicate_heading_ids_are_unique(tmp_path):
    md = "## 重复\n\n## 重复\n"
    html, meta = mod.render_markdown_body(md, base_dir=str(tmp_path), toc=False)
    assert 'id="重复"' in html
    assert 'id="重复-1"' in html
    assert len([h for h in meta["headings"] if h[0] == 2]) == 2


def test_error_cases_exit_1_cleanly(tmp_path, capsys):
    missing = tmp_path / "missing.md"
    assert mod.main([str(missing)]) == 1
    assert "不存在" in capsys.readouterr().err

    empty = _write(tmp_path, "empty.md", "   \n\n")
    assert mod.main([str(empty)]) == 1
    assert "空文件" in capsys.readouterr().err

    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00invalid")
    assert mod.main([str(bad)]) == 1
    err = capsys.readouterr().err
    assert "UTF-8" in err and "Traceback" not in err


def test_main_success_writes_file(tmp_path, capsys):
    md = _write(tmp_path, "a.md", "# 标题\n\n段落\n")
    out = tmp_path / "custom.html"
    rc = mod.main([str(md), "-o", str(out), "--no-toc"])
    assert rc == 0
    assert out.is_file()
    html = out.read_text(encoding="utf-8")
    assert "<h1" in html and "段落" in html
    assert "class=\"toc\"" not in html
    assert "已生成 HTML" in capsys.readouterr().err
