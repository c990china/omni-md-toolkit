"""站点地图与导航树 site_map：XML/JSON 产物、slug、边界与只读性。"""
import json
import os
import time
import xml.etree.ElementTree as ET

import pytest
from conftest import load_script

site_map = load_script("site_map")

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
FIXED_TS = time.mktime((2025, 1, 2, 12, 0, 0, 0, 0, -1))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (FIXED_TS, FIXED_TS))
    return path


def run(capsys, *argv):
    rc = site_map.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


@pytest.fixture
def corpus(tmp_path):
    root = tmp_path / "docs"
    write(root / "a.md", (
        "# Alpha *Title* `code`\n\n"
        "## Section\n\n"
        "## Section\n\n"
        "### Sub [link](https://example.com)\n\n"
        "```md\n"
        "# not a heading\n"
        "## also not\n"
        "```\n"
    ))
    write(root / "空文件.md", "")
    write(root / "无标题.md", "## Only H2\n\n正文。\n")
    write(root / "sub" / "中文 文件.md", "# 中文 标题 & 符号\n\n## 重复\n\n## 重复\n")
    write(root / "sub" / "a & b.markdown", "# Special\n")
    write(root / "_hidden" / "x.md", "# Hidden\n")
    write(root / ".git" / "y.md", "# Git\n")
    write(root / "drafts" / "draft.md", "# Draft\n")
    return root


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*.md") if "_site_map" not in p.parts
    } | {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*.markdown")
    }


# ---------------------------------------------------------------- sitemap.xml

def test_sitemap_parses_and_urls_match_files(corpus, capsys):
    before = snapshot(corpus)
    rc, out, err = run(capsys, corpus)
    assert rc == 0 and err == ""
    assert str(corpus / "_site_map") in out

    xml_path = corpus / "_site_map" / "sitemap.xml"
    raw = xml_path.read_text(encoding="utf-8")
    assert raw.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert "http://www.sitemaps.org/schemas/sitemap/0.9" in raw
    root = ET.fromstring(raw)
    assert root.tag == NS + "urlset"
    urls = root.findall(NS + "url")
    assert len(urls) == 6
    assert all(u.find(NS + "changefreq") is None for u in urls)

    locs = [u.find(NS + "loc").text for u in urls]
    assert locs == [
        "a.md",
        "drafts/draft.md",
        "sub/a%20%26%20b.markdown",
        "sub/%E4%B8%AD%E6%96%87%20%E6%96%87%E4%BB%B6.md",
        "%E6%97%A0%E6%A0%87%E9%A2%98.md",
        "%E7%A9%BA%E6%96%87%E4%BB%B6.md",
    ]
    assert all(u.find(NS + "lastmod").text == "2025-01-02" for u in urls)
    assert snapshot(corpus) == before


def test_xml_comment_when_no_base_url(corpus, capsys):
    rc, _, _ = run(capsys, corpus)
    assert rc == 0
    raw = (corpus / "_site_map" / "sitemap.xml").read_text(encoding="utf-8")
    assert "<!--" in raw and "base_url" in raw


def test_base_url_trailing_slash_normalized_and_ampersand_escaped(tmp_path, capsys):
    root = tmp_path / "docs"
    write(root / "a.md", "# A\n")
    write(root / "sub" / "b c.md", "# B\n")

    rc, _, _ = run(capsys, root, "--out", tmp_path / "o1", "--base-url", "https://example.com/docs/")
    assert rc == 0
    rc, _, _ = run(capsys, root, "--out", tmp_path / "o2", "--base-url", "https://example.com/docs")
    assert rc == 0
    xml1 = (tmp_path / "o1" / "sitemap.xml").read_text(encoding="utf-8")
    xml2 = (tmp_path / "o2" / "sitemap.xml").read_text(encoding="utf-8")
    assert xml1 == xml2
    root_el = ET.fromstring(xml1)
    locs = [u.find(NS + "loc").text for u in root_el.findall(NS + "url")]
    assert locs == ["https://example.com/docs/a.md", "https://example.com/docs/sub/b%20c.md"]

    rc, _, _ = run(capsys, root, "--out", tmp_path / "o3",
                   "--base-url", "https://example.com/d?a=1&b=2")
    assert rc == 0
    raw = (tmp_path / "o3" / "sitemap.xml").read_text(encoding="utf-8")
    assert "&amp;" in raw
    parsed = ET.fromstring(raw)
    assert parsed.find(NS + "url").find(NS + "loc").text.startswith(
        "https://example.com/d?a=1&b=2/")


# ---------------------------------------------------------------- nav.json

def test_nav_json_titles_headings_slugs_and_order(corpus, capsys):
    rc, _, _ = run(capsys, corpus)
    assert rc == 0
    nav = json.loads((corpus / "_site_map" / "nav.json").read_text(encoding="utf-8"))
    assert nav["count"] == 6
    assert nav["base_url"] is None
    assert [d["path"] for d in nav["docs"]] == sorted(d["path"] for d in nav["docs"])

    by_path = {d["path"]: d for d in nav["docs"]}
    a = by_path["a.md"]
    assert a["title"] == "Alpha Title code"
    assert [h["text"] for h in a["headings"]] == ["Alpha Title code", "Section", "Section", "Sub link"]
    assert [h["level"] for h in a["headings"]] == [1, 2, 2, 3]
    slugs = [h["slug"] for h in a["headings"]]
    assert slugs == ["alpha-title-code", "section", "section-1", "sub-link"]
    assert "not a heading" not in [h["text"] for h in a["headings"]]

    empty = by_path["空文件.md"]
    assert empty["title"] == "空文件" and empty["headings"] == []
    noh1 = by_path["无标题.md"]
    assert noh1["title"] == "无标题"
    assert [h["slug"] for h in noh1["headings"]] == ["only-h2"]

    cn = by_path["sub/中文 文件.md"]
    assert cn["title"] == "中文 标题 & 符号"
    assert [h["slug"] for h in cn["headings"]] == ["中文-标题--符号", "重复", "重复-1"]
    special = by_path["sub/a & b.markdown"]
    assert "%26" in special["url"] and "%20" in special["url"]
    for doc in nav["docs"]:
        assert len({h["slug"] for h in doc["headings"]}) == len(doc["headings"])


def test_depth_limits_headings_and_validates(corpus, capsys):
    rc, out, _ = run(capsys, corpus, "--out", "-", "--depth", "2")
    assert rc == 0
    nav = json.loads(out)
    a = {d["path"]: d for d in nav["docs"]}["a.md"]
    assert [h["level"] for h in a["headings"]] == [1, 2, 2]

    for bad in ("0", "7"):
        rc, out, err = run(capsys, corpus, "--out", "-", "--depth", bad)
        assert rc == 1 and out == "" and "1 到 6" in err


# ---------------------------------------------------------------- 过滤与输出形态

def test_no_recursive_and_exclude(corpus, capsys):
    rc, out, _ = run(capsys, corpus, "--out", "-", "--no-recursive")
    assert rc == 0
    nav = json.loads(out)
    assert [d["path"] for d in nav["docs"]] == ["a.md", "无标题.md", "空文件.md"]

    rc, out, _ = run(capsys, corpus, "--out", "-", "--exclude", "drafts/*", "--exclude", "sub/*")
    assert rc == 0
    nav = json.loads(out)
    assert "drafts/draft.md" not in [d["path"] for d in nav["docs"]]
    assert not any(d["path"].startswith("sub/") for d in nav["docs"])

    rc, _, _ = run(capsys, corpus, "--out", "-", "--exclude", "nothing/**/matches")
    assert rc == 0


def test_out_dash_json_single_line(corpus, capsys):
    rc, out, err = run(capsys, corpus, "--out", "-", "--json")
    assert rc == 0 and err == ""
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 1
    nav = json.loads(lines[0])
    assert nav["count"] == 6 and "docs" in nav
    assert not (corpus / "_site_map").exists()


def test_json_flag_writes_files_and_stdout_single_line(tmp_path, capsys):
    root = tmp_path / "docs"
    write(root / "a.md", "# A\n")
    out_dir = tmp_path / "elsewhere" / "site"
    rc, out, err = run(capsys, root, "--out", out_dir, "--json")
    assert rc == 0 and err == ""
    data = json.loads(out.strip())
    assert data["count"] == 1
    assert (out_dir / "sitemap.xml").is_file()
    saved = json.loads((out_dir / "nav.json").read_text(encoding="utf-8"))
    assert saved["docs"] == data["docs"]


# ---------------------------------------------------------------- 错误与稳定性

def test_empty_and_missing_directory_errors_without_artifacts(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    rc, out, err = run(capsys, empty)
    assert rc == 1 and out == "" and "错误" in err and not (empty / "_site_map").exists()

    missing = tmp_path / "missing"
    rc, out, err = run(capsys, missing)
    assert rc == 1 and out == "" and "错误" in err and "不存在" in err

    not_dir = write(tmp_path / "file.md", "# F\n")
    out_dir = tmp_path / "should_not_exist"
    rc, out, err = run(capsys, not_dir, "--out", out_dir)
    assert rc == 1 and "不是目录" in err and not out_dir.exists()


def test_repeated_runs_stable_except_generated(corpus, capsys):
    rc, _, _ = run(capsys, corpus, "--out", corpus.parent / "s1")
    assert rc == 0
    rc, _, _ = run(capsys, corpus, "--out", corpus.parent / "s2")
    assert rc == 0
    s1 = corpus.parent / "s1"
    s2 = corpus.parent / "s2"
    assert (s1 / "sitemap.xml").read_text(encoding="utf-8") == \
        (s2 / "sitemap.xml").read_text(encoding="utf-8")
    n1 = json.loads((s1 / "nav.json").read_text(encoding="utf-8"))
    n2 = json.loads((s2 / "nav.json").read_text(encoding="utf-8"))
    n1.pop("generated")
    n2.pop("generated")
    assert n1 == n2


def test_existing_artifacts_overwritten_and_inputs_untouched(corpus, capsys):
    before = snapshot(corpus)
    out_dir = corpus / "_site_map"
    out_dir.mkdir()
    (out_dir / "sitemap.xml").write_text("old", encoding="utf-8")
    (out_dir / "nav.json").write_text("old", encoding="utf-8")
    rc, _, _ = run(capsys, corpus)
    assert rc == 0
    assert ET.fromstring((out_dir / "sitemap.xml").read_text(encoding="utf-8")) is not None
    assert json.loads((out_dir / "nav.json").read_text(encoding="utf-8"))["count"] == 6
    assert snapshot(corpus) == before
