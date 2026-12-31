"""Markdown 语料订阅源生成（feed_gen）：RSS 2.0 / Atom 1.0 XML 合法性、frontmatter 元数据与边界。"""
import json
import os
import xml.etree.ElementTree as ET

from conftest import load_script

ATOM_NS = "http://www.w3.org/2005/Atom"
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"


def _write(root, name, text, encoding="utf-8"):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding=encoding)
    return p


def _run(mod, capsys, *argv):
    rc = mod.main(list(argv))
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _rss_items(data):
    root = ET.fromstring(data)
    assert root.tag == "rss"
    channel = root.find("channel")
    assert channel is not None
    return root, channel, channel.findall("item")


def _atom_entries(data):
    root = ET.fromstring(data)
    assert root.tag == "{%s}feed" % ATOM_NS
    return root, root.findall("{%s}entry" % ATOM_NS)


def _text(node, tag):
    child = node.find(tag)
    if child is None:
        child = node.find("{%s}%s" % (ATOM_NS, tag))
    assert child is not None, tag
    return child.text or ""


# ---------------------------------------------------------------- XML 合法性

def test_rss_and_atom_outputs_parse_and_match_md_count(tmp_path, capsys):
    fg = load_script("feed_gen")
    for i in range(3):
        _write(tmp_path, "a%d.md" % i, "---\ntitle: Doc %d\ndate: 2024-01-0%d\n---\n\nBody %d\n" % (i, i + 1, i))
    out_rss = tmp_path / "rss.xml"
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--out", str(out_rss), "--base-url", "https://e.com")
    assert rc == 0, err
    _, _, items = _rss_items(out_rss.read_bytes())
    assert len(items) == 3

    out_atom = tmp_path / "atom.xml"
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "atom", "--out", str(out_atom), "--base-url", "https://e.com")
    assert rc == 0, err
    _, entries = _atom_entries(out_atom.read_bytes())
    assert len(entries) == 3

    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "both", "--base-url", "https://e.com")
    assert rc == 0, err
    dir_out = tmp_path / "_feed_gen"
    assert (dir_out / "rss.xml").is_file() and (dir_out / "atom.xml").is_file()
    _, _, items = _rss_items((dir_out / "rss.xml").read_bytes())
    _, entries = _atom_entries((dir_out / "atom.xml").read_bytes())
    assert len(items) == len(entries) == 3


# ---------------------------------------------------------------- frontmatter 元数据

def test_frontmatter_metadata_in_rss_and_atom(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "post.md", (
        "---\n"
        "title: \"Front & Title\"\n"
        "date: 2024-03-05T08:30:00+08:00\n"
        "updated: 2024-03-06\n"
        "author: 张三\n"
        "description: 摘要文本\n"
        "tags: [alpha, \"b, c\"]\n"
        "link: https://example.com/custom\n"
        "guid: custom-guid-1\n"
        "---\n\n# Ignored H1\n\n正文段落。\n"
    ))
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--include-content")
    assert rc == 0, err
    _, channel, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert _text(channel, "language") == "zh-CN"
    item = items[0]
    assert _text(item, "title") == "Front & Title"
    assert _text(item, "link") == "https://example.com/custom"
    guid = item.find("guid")
    assert guid is not None and guid.get("isPermaLink") == "false" and guid.text == "custom-guid-1"
    assert _text(item, "pubDate") == "Tue, 05 Mar 2024 00:30:00 +0000"
    assert _text(item, "description") == "摘要文本"
    assert [c.text for c in item.findall("category")] == ["alpha", "b, c"]
    assert _text(item, "author") == "张三"
    enc = item.find("{%s}encoded" % CONTENT_NS)
    assert enc is not None and "正文段落" in (enc.text or "")

    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "atom")
    assert rc == 0, err
    feed, entries = _atom_entries((tmp_path / "_feed_gen" / "atom.xml").read_bytes())
    entry = entries[0]
    assert _text(entry, "id") == "custom-guid-1"
    assert _text(entry, "title") == "Front & Title"
    assert _text(entry, "published") == "2024-03-05T00:30:00Z"
    assert _text(entry, "updated") == "2024-03-06T00:00:00Z"
    assert _text(entry, "summary") == "摘要文本"
    content = entry.find("{%s}content" % ATOM_NS)
    assert content is not None and content.get("type") == "html" and "正文段落" in (content.text or "")
    terms = [c.get("term") for c in entry.findall("{%s}category" % ATOM_NS)]
    assert terms == ["alpha", "b, c"]
    author = entry.find("{%s}author/{%s}name" % (ATOM_NS, ATOM_NS))
    assert author is not None and author.text == "张三"
    assert feed.find("{%s}id" % ATOM_NS) is not None
    assert feed.find("{%s}link[@rel='self']" % ATOM_NS) is not None


def test_metadata_fallbacks_h1_stem_mtime_author_paragraph(tmp_path, capsys):
    fg = load_script("feed_gen")
    a = _write(tmp_path, "h1doc.md", "# 来自 H1 的标题\n\n第一段摘要内容。\n\n第二段。\n")
    _write(tmp_path, "plain_name.md", "没有标题也没有 frontmatter。\n")
    os.utime(a, (1_700_000_000, 1_700_000_000))     # 2023-11-14T22:13:20Z
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--sort", "path", "--author", "默认作者")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert [it.find("title").text for it in items] == ["来自 H1 的标题", "plain_name"]
    assert items[0].find("description").text == "第一段摘要内容。"
    assert items[0].find("author").text == "默认作者"
    assert items[1].find("description").text.startswith("没有标题也没有 frontmatter")
    assert items[1].find("pubDate").text is not None
    # 无 --author 时回退「未知作者」
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--sort", "path")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert items[0].find("author").text == "未知作者"


def test_description_fallback_truncates_to_200(tmp_path, capsys):
    fg = load_script("feed_gen")
    long_para = "字" * 260
    _write(tmp_path, "long.md", "---\ntitle: Long\n---\n\n" + long_para + "\n")
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert items[0].find("description").text == "字" * 200


# ---------------------------------------------------------------- 转义与正文 HTML

def test_escaping_and_control_chars_roundtrip(tmp_path, capsys):
    fg = load_script("feed_gen")
    title = "A & B <tag> \"quote\" 'single' `code` 中文 🚀"
    body = "段落含 <script>alert(1)</script> & **粗体** 与 [链接](https://e.com/?a=1&b=2) 以及 `a<b`。\x01\x07\n\n- 列表 <b>x</b>\n"
    escaped_title = title.replace("\\", "\\\\").replace('"', '\\"')
    _write(tmp_path, "esc.md", '---\ntitle: "' + escaped_title + '"\ndate: 2024-02-01\n---\n\n' + body)
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "both", "--include-content")
    assert rc == 0, err
    rss_bytes = (tmp_path / "_feed_gen" / "rss.xml").read_bytes()
    atom_bytes = (tmp_path / "_feed_gen" / "atom.xml").read_bytes()
    _, _, items = _rss_items(rss_bytes)
    assert items[0].find("title").text == title
    html_content = items[0].find("{%s}encoded" % CONTENT_NS).text
    assert "<script>" not in html_content
    assert "&lt;script&gt;" in html_content
    assert "<strong>粗体</strong>" in html_content
    assert "<code>a&lt;b</code>" in html_content
    assert "<a href=\"https://e.com/?a=1&amp;b=2\">链接</a>" in html_content
    assert "<li>列表 &lt;b&gt;x&lt;/b&gt;</li>" in html_content
    assert "\x01" not in rss_bytes.decode("utf-8") and "\x07" not in rss_bytes.decode("utf-8")
    _, entries = _atom_entries(atom_bytes)
    assert entries[0].find("{%s}title" % ATOM_NS).text == title


def test_inline_javascript_link_is_not_emitted(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "x.md", "---\ntitle: X\n---\n\n[点我](javascript:alert(1))\n")
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--include-content")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    content = items[0].find("{%s}encoded" % CONTENT_NS).text
    assert "javascript:" not in content and "点我" in content


# ---------------------------------------------------------------- URL、排序、过滤

def test_base_url_slash_and_url_encoding(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "子目录/我的 文章.md", "---\ntitle: T\ndate: 2024-01-01\n---\n\nbody\n")
    for base in ("https://e.com/blog", "https://e.com/blog/"):
        rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--base-url", base)
        assert rc == 0, err
        _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
        link = items[0].find("link").text
        assert link == "https://e.com/blog/" + "%E5%AD%90%E7%9B%AE%E5%BD%95/%E6%88%91%E7%9A%84%20%E6%96%87%E7%AB%A0.md"
        assert items[0].find("guid").text == link
    # 无 base-url：相对路径且 stderr 有提示
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss")
    assert rc == 0 and "--base-url" in err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert items[0].find("link").text.startswith("%E5%AD%90")


def test_sort_date_desc_and_path_asc(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "b.md", "---\ntitle: B\ndate: 2024-01-02\n---\n\nb\n")
    _write(tmp_path, "a.md", "---\ntitle: A\ndate: 2024-01-02\n---\n\na\n")
    _write(tmp_path, "c.md", "---\ntitle: C\ndate: 2024-01-03\n---\n\nc\n")
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--sort", "date")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert [it.find("title").text for it in items] == ["C", "A", "B"]
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--sort", "path")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert [it.find("title").text for it in items] == ["A", "B", "C"]


def test_limit_ext_recursive_ignore(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "one.md", "---\ntitle: One\ndate: 2024-01-03\n---\n\n1\n")
    _write(tmp_path, "two.MARKDOWN", "---\ntitle: Two\ndate: 2024-01-02\n---\n\n2\n")
    _write(tmp_path, "sub/three.md", "---\ntitle: Three\ndate: 2024-01-01\n---\n\n3\n")
    _write(tmp_path, "skip/ignored.md", "---\ntitle: Ignored\ndate: 2023-12-31\n---\n\n4\n")
    _write(tmp_path, "note.txt", "not markdown")

    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--limit", "1")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert [it.find("title").text for it in items] == ["One"]

    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--no-recursive")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert sorted(it.find("title").text for it in items) == ["One", "Two"]

    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--ext", ".markdown")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert [it.find("title").text for it in items] == ["Two"]

    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--ignore", "skip/*")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert sorted(it.find("title").text for it in items) == ["One", "Three", "Two"]


def test_duplicate_titles_and_guids_are_unique(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "a.md", "---\ntitle: 同名\nguid: same-id\n---\n\n# 同名\n\nbody\n")
    _write(tmp_path, "b.md", "---\ntitle: 同名\nguid: same-id\n---\n\n# 同名\n\nbody\n")
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--sort", "path")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    guids = [it.find("guid").text for it in items]
    assert len(guids) == 2 and len(set(guids)) == 2


# ---------------------------------------------------------------- check / json / -o / 稳定性

def test_check_equal_zero_and_drift_one(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "a.md", "---\ntitle: A\ndate: 2024-01-01\n---\n\nbody\n")
    rss_path = tmp_path / "rss.xml"
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--out", str(rss_path))
    assert rc == 0, err
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--check", str(rss_path))
    assert rc == 0, err
    rss_path.write_bytes(rss_path.read_bytes() + b"\n")
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--check", str(rss_path))
    assert rc == 1 and "重新生成" in err
    # 缺失 check 文件与 --check/--out 互斥
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--check", str(tmp_path / "nope.xml"))
    assert rc != 0 and "--check" in err
    rc, _, err = _run(fg, capsys, str(tmp_path), "--check", str(rss_path), "--out", str(tmp_path / "o.xml"))
    assert rc != 0 and "互斥" in err


def test_out_dash_stdout_and_json_single_line(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "a.md", "---\ntitle: A\ndate: 2024-01-01\n---\n\nbody\n")
    rc, out, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--out", "-")
    assert rc == 0, err
    _, _, items = _rss_items(out.encode("utf-8"))
    assert len(items) == 1

    rc, out, err = _run(fg, capsys, str(tmp_path), "--format", "atom", "--out", "-", "--json")
    assert rc == 0, err
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["format"] == "atom" and payload["items"] == 1 and payload["out"] == "-"

    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "both", "--out", "-")
    assert rc != 0 and "冲突" in err


def test_o_alias_and_json_file_output(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "a.md", "---\ntitle: A\ndate: 2024-01-01\n---\n\nbody\n")
    target = tmp_path / "custom.xml"
    rc, out, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "-o", str(target), "--json")
    assert rc == 0, err
    payload = json.loads(out)
    assert payload["format"] == "rss" and payload["items"] == 1
    assert payload["generated"] == [str(target)]
    assert target.is_file()
    _, _, items = _rss_items(target.read_bytes())
    assert len(items) == 1


def test_repeated_runs_byte_stable_and_input_untouched(tmp_path, capsys):
    fg = load_script("feed_gen")
    src = _write(tmp_path, "a.md", "---\ntitle: A\ndate: 2024-01-01\n---\n\nbody\n")
    before = src.read_bytes()
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "both", "--include-content")
    assert rc == 0, err
    first_rss = (tmp_path / "_feed_gen" / "rss.xml").read_bytes()
    first_atom = (tmp_path / "_feed_gen" / "atom.xml").read_bytes()
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "both", "--include-content")
    assert rc == 0, err
    assert (tmp_path / "_feed_gen" / "rss.xml").read_bytes() == first_rss
    assert (tmp_path / "_feed_gen" / "atom.xml").read_bytes() == first_atom
    assert src.read_bytes() == before


# ---------------------------------------------------------------- 边界与降级

def test_error_cases_chinese_nonzero_no_partial_files(tmp_path, capsys):
    fg = load_script("feed_gen")
    # 缺失目录
    rc, out, err = _run(fg, capsys, str(tmp_path / "missing"))
    assert rc != 0 and "不存在" in err
    # DIR 是文件
    f = _write(tmp_path, "file.md", "# T\n")
    rc, _, err = _run(fg, capsys, str(f))
    assert rc != 0 and "不是目录" in err
    # 空目录（无 md）
    empty = tmp_path / "empty"
    empty.mkdir()
    rc, _, err = _run(fg, capsys, str(empty), "--out", str(tmp_path / "out_never"))
    assert rc != 0 and "Markdown" in err
    assert not (tmp_path / "out_never").exists()
    # 非法 --format
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "json")
    assert rc != 0 and "--format" in err
    # --out 指向已有普通文件
    existing = _write(tmp_path, "existing.xml", "old")
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--out", str(existing))
    assert rc != 0 and "--out" in err
    assert existing.read_text(encoding="utf-8") == "old"
    # --limit 负数
    rc, _, err = _run(fg, capsys, str(tmp_path), "--limit", "-1")
    assert rc != 0 and "--limit" in err


def test_bom_crlf_non_utf8_invalid_frontmatter_degrade(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "bom.md", "\ufeff---\r\ntitle: BOM Doc\r\ndate: 2024-05-01\r\n---\r\n\r\nBody\r\n")
    _write(tmp_path, "badfm.md", "---\ntitle: \"unclosed\n---\n\n# 降级标题\n\n段落。\n")
    (tmp_path / "gbk.md").write_bytes("标题\n正文".encode("gbk"))
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--sort", "path")
    assert rc == 0, err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    titles = [it.find("title").text for it in items]
    assert titles == ["降级标题", "BOM Doc"]
    assert "frontmatter" in err and "gbk.md" in err


def test_invalid_date_in_sort_date_falls_back_mtime_and_warns(tmp_path, capsys):
    fg = load_script("feed_gen")
    p = _write(tmp_path, "bad_date.md", "---\ntitle: Bad\ndate: 2024-13-99\n---\n\nbody\n")
    os.utime(p, (1_700_000_000, 1_700_000_000))
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "rss", "--sort", "date")
    assert rc == 0, err
    assert "日期格式非法" in err
    _, _, items = _rss_items((tmp_path / "_feed_gen" / "rss.xml").read_bytes())
    assert items[0].find("pubDate").text == "Tue, 14 Nov 2023 22:13:20 +0000"


def test_empty_file_does_not_crash(tmp_path, capsys):
    fg = load_script("feed_gen")
    _write(tmp_path, "empty.md", "")
    rc, _, err = _run(fg, capsys, str(tmp_path), "--format", "atom")
    assert rc == 0, err
    _, entries = _atom_entries((tmp_path / "_feed_gen" / "atom.xml").read_bytes())
    assert len(entries) == 1
    assert entries[0].find("{%s}title" % ATOM_NS).text == "empty"
