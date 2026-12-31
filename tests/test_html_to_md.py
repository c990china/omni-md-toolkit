"""HTML → Markdown：元素映射、正文抽取、编码与边界用例。"""
import os
import subprocess
import sys

from conftest import REPO_ROOT, SCRIPTS, load_script

HTML_TO_MD = SCRIPTS / "html_to_md.py"


def conv(html, **kwargs):
    mod = load_script("html_to_md")
    return mod.html_to_md(html, **kwargs)


# ---------------------------------------------------------------- 元素映射

def test_headings_paragraphs_and_hr():
    out = conv("<h1>一级</h1><h2>二级</h2><h6>六级</h6><p>正文段落。</p><hr>")
    assert out == "# 一级\n\n## 二级\n\n###### 六级\n\n正文段落。\n\n---\n"


def test_nested_lists_unordered_and_ordered():
    html = ("<ul><li>外层一<ul><li>内层 A</li><li>内层 B</li></ul></li>"
            "<li>外层二</li></ul>"
            "<ol><li>第一</li><li>第二</li></ol>")
    out = conv(html)
    assert "- 外层一\n    - 内层 A\n    - 内层 B" in out
    assert "- 外层二" in out
    assert "1. 第一\n2. 第二" in out


def test_table_with_header_and_alignment():
    html = ('<table><thead><tr><th align="left">名称</th>'
            '<th style="text-align:center">数量</th>'
            '<th align="right">金额</th></tr></thead>'
            '<tbody><tr><td>A</td><td>2</td><td>3</td></tr></tbody></table>')
    out = conv(html)
    lines = out.strip().splitlines()
    assert lines[0] == "| 名称 | 数量 | 金额 |"
    assert lines[1] == "| :--- | :---: | ---: |"
    assert lines[2] == "| A | 2 | 3 |"


def test_table_without_th_uses_first_row_as_header_and_escapes_pipe():
    out = conv("<table><tr><td>a|b</td><td>c</td></tr><tr><td>1</td><td>2</td></tr></table>")
    lines = out.strip().splitlines()
    assert lines[0] == "| a\\|b | c |"
    assert lines[1] == "| --- | --- |"
    assert lines[2] == "| 1 | 2 |"


def test_pre_code_block_keeps_language_and_indentation():
    html = '<pre><code class="language-python">def f():\n    return 1\n</code></pre>'
    out = conv(html)
    assert out == "```python\ndef f():\n    return 1\n```\n"


def test_inline_code_and_entities():
    html = "<p>用 <code>&lt;tag&gt;</code>&nbsp;&amp;&nbsp;&quot;x&quot; 测试</p>"
    out = conv(html)
    assert "`<tag>`" in out
    assert "&" in out and '"x"' in out and "&nbsp;" not in out


def test_blockquote_nested():
    html = "<blockquote><p>外层</p><blockquote><p>内层</p></blockquote></blockquote>"
    out = conv(html)
    assert "> 外层" in out
    assert "> > 内层" in out


def test_strong_em_br_links_images():
    html = ('<p><strong>粗</strong> <b>粗2</b> <em>斜</em> <i>斜2</i><br>'
            '换行 <a href="https://example.com">链接</a> '
            '<img src="/a.png" alt="图"></p>')
    out = conv(html, base_url="https://cdn.example.com/dir/")
    assert "**粗**" in out and "**粗2**" in out
    assert "*斜*" in out and "*斜2*" in out
    assert "  \n换行" in out
    assert "[链接](https://example.com)" in out
    assert "![图](https://cdn.example.com/a.png)" in out


def test_dl_dt_dd():
    out = conv("<dl><dt>术语</dt><dd>解释</dd><dt>术语二</dt><dd>解释二</dd></dl>")
    assert "**术语**" in out and ": 解释" in out
    assert "**术语二**" in out and ": 解释二" in out


# ---------------------------------------------------------------- 选项

def test_base_url_resolves_relative_links_and_leaves_absolute():
    html = '<a href="x/y.html">相对</a><a href="https://other.test/p">绝对</a><a href="#sec">锚</a>'
    out = conv(html, base_url="https://example.com/base/page.html")
    assert "[相对](https://example.com/base/x/y.html)" in out
    assert "[绝对](https://other.test/p)" in out
    assert "[锚](#sec)" in out


def test_no_images_drops_images():
    html = '<p>前 <img src="a.png" alt="图"> 后</p>'
    out = conv(html, images=False)
    assert "![图]" not in out and "图" not in out
    assert "前" in out and "后" in out


def test_keep_links_default_and_links_off():
    html = '<a href="https://e.test">文字</a>'
    assert conv(html) == "[文字](https://e.test)\n"
    assert conv(html, links=False) == "文字\n"


def test_main_only_extracts_article_and_drops_chrome():
    html = """
    <html><head><title>页面标题</title></head><body>
      <header><a href="/">站点</a></header>
      <nav><ul><li><a href="/a">导航一</a></li><li><a href="/b">导航二</a></li></ul></nav>
      <main><article>
        <h1>正文标题</h1>
        <p>这是正文第一段，包含足够多的文字内容用于密度评分。</p>
        <p>这是正文第二段，继续提供正文文字。</p>
      </article></main>
      <aside><p>侧栏广告</p></aside>
      <footer><p>版权所有 © 2026</p></footer>
      <iframe src="ad.html">内嵌</iframe>
      <noscript>无脚本</noscript>
      <svg><text>矢量</text></svg>
      <form><input value="x">表单</form>
    </body></html>
    """
    out = conv(html, main_only=True)
    assert "正文标题" in out and "这是正文第一段" in out
    for dropped in ("导航一", "站点", "侧栏广告", "版权所有", "内嵌", "无脚本", "矢量", "表单", "页面标题"):
        assert dropped not in out, dropped


def test_main_only_prefers_article_over_link_heavy_sidebar_wrapper():
    links = "".join('<div><a href="/p%d">菜单条目 %d</a></div>' % (i, i) for i in range(30))
    html = ('<body><div class="wrap"><div class="sidebar">%s</div>'
            '<div class="content"><p>真正的正文内容，比导航链接有意义得多。</p></div></div></body>'
            % links)
    out = conv(html, main_only=True)
    assert "真正的正文内容" in out
    assert "菜单条目" not in out


# ---------------------------------------------------------------- 边界

def test_empty_html_returns_empty_string():
    assert conv("") == ""
    assert conv("<html><body></body></html>") == ""


def test_malformed_unclosed_tags_do_not_crash():
    out = conv("<p>第一段<p>第二段<ul><li>条目一<li>条目二</ul><div><strong>未闭合")
    assert "第一段" in out and "第二段" in out
    assert "- 条目一" in out and "- 条目二" in out
    assert "**未闭合**" in out


def test_script_style_text_does_not_leak_and_comments_dropped():
    html = ("<html><head><style>body{color:red}</style></head><body>"
            "<!-- 隐藏注释 --><script>var secret = 'LEAK';</script>"
            "<p>可见正文</p></body></html>")
    out = conv(html)
    assert "可见正文" in out
    assert "LEAK" not in out and "color:red" not in out and "隐藏注释" not in out


def test_large_attribute_value_is_preserved():
    big = "a" * 50000
    html = '<p><a href="https://e.test/%s">大链接</a></p>' % big
    out = conv(html)
    assert big in out and "[大链接](" in out


# ---------------------------------------------------------------- CLI 与编码

def _run_cli(*args, stdin=None):
    # 必须保留 SYSTEMROOT 等系统环境变量：Windows 上清空环境会让解释器拿不到随机数而启动失败
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(HTML_TO_MD), *args],
        input=stdin, capture_output=True, cwd=str(REPO_ROOT), env=env, check=False)


def test_cli_stdin_to_stdout_and_output_file(tmp_path):
    html = "<h1>标题</h1><p>正文</p>".encode("utf-8")
    r = _run_cli("-", stdin=html)
    assert r.returncode == 0
    assert r.stdout.decode("utf-8") == "# 标题\n\n正文\n"

    src = tmp_path / "page.html"
    dst = tmp_path / "page.md"
    src.write_bytes("<p>写文件</p>".encode("utf-8"))
    r = _run_cli(str(src), "-o", str(dst))
    assert r.returncode == 0
    assert dst.read_text(encoding="utf-8") == "写文件\n"


def test_gbk_encoded_file_is_decoded(tmp_path):
    src = tmp_path / "gbk.html"
    src.write_bytes("<p>中文正文，GBK 编码。</p>".encode("gbk"))
    r = _run_cli(str(src))
    assert r.returncode == 0
    assert "中文正文，GBK 编码。" in r.stdout.decode("utf-8")


def test_missing_file_gives_clean_error(tmp_path):
    r = _run_cli(str(tmp_path / "nope.html"))
    assert r.returncode == 1
    err = r.stderr.decode("utf-8")
    assert "文件不存在" in err and "Traceback" not in err


def test_undecodable_file_gives_clean_error(tmp_path):
    src = tmp_path / "bad.html"
    # 既不是合法 UTF-8，也不是合法 GBK 的字节序列
    src.write_bytes(b"\xff\xfe\x80\x81\xff")
    r = _run_cli(str(src))
    assert r.returncode == 1
    err = r.stderr.decode("utf-8")
    assert "无法解码" in err and "Traceback" not in err


def test_registered_as_cli_subcommand():
    from omni_md_toolkit import cli
    assert "html_to_md" in cli.COMMANDS
    assert (cli.scripts_dir() / "html_to_md.py").is_file()
