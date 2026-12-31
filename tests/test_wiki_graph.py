# -*- coding: utf-8 -*-
"""wiki_graph：Markdown 知识库反链图与 Graphviz DOT 导出。"""
import json

import pytest

from conftest import load_script


@pytest.fixture
def wg():
    return load_script("wiki_graph")


def write(root, rel, text, encoding="utf-8"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


def read_report(root, out_rel="_wiki_graph/backlinks.json"):
    return json.loads((root / out_rel).read_text(encoding="utf-8"))


def test_zero_miss_all_link_kinds(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "b.md", "# B\n")
    write(root, "Page.md", "# Page\n\n## Assets\n")
    write(root, "b/My Page.md", "# My Page\n")
    (root / "img").mkdir(parents=True)
    (root / "img/pic.png").write_bytes(b"\x89PNG\r\n")
    write(root, "a.md",
          "# A\n"
          "\n"
          "inline [B](b.md) and ![pic](img/pic.png)\n"
          "[T](b.md \"Title\") [P](<b/My Page.md>)\n"
          "[R][r1] [b][]\n"
          "[[Page]] [[Page|Alias]] [[Page#Assets]]\n"
          "<a href=\"b.md\">x</a> <img src=\"img/pic.png\">\n"
          "<https://example.com/x>\n"
          "\n"
          "[r1]: b.md\n"
          "[b]: b.md\n")
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    edges = report["edges"]
    assert len(edges) == 11
    assert report["docs"] == 4
    a_edges = [e for e in edges if e["source"] == "a.md"]
    assert [(e["line"], e["kind"], e["raw_target"]) for e in a_edges] == [
        (3, "inline", "b.md"),
        (3, "image", "img/pic.png"),
        (4, "inline", "b.md"),
        (4, "inline", "b/My Page.md"),
        (5, "reference", "b.md"),
        (5, "reference", "b.md"),
        (6, "wikilink", "Page"),
        (6, "wikilink", "Page"),
        (6, "wikilink", "Page#Assets"),
        (7, "html", "b.md"),
        (7, "html", "img/pic.png"),
    ]
    wiki_anchor = [e for e in a_edges if e["raw_target"] == "Page#Assets"][0]
    assert wiki_anchor["anchor"] == "Assets"
    assert wiki_anchor["resolved"] == "Page.md"
    assert all(e["status"] == "ok" for e in a_edges)
    assert a_edges[0]["col"] == 8
    assert a_edges[1]["col"] == 22
    summary = report["summary"]
    assert summary == {
        "docs": 4, "links": 11, "resolved": 11, "broken": 0,
        "external": 0, "orphans": 0, "backlink_edges": 11,
    }
    assert report["broken"] == []


def test_backlinks_and_forward_strict_consistency(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "cycle.md", "[two](two.md)\n[self](cycle.md)\n")
    write(root, "two.md", "[back](cycle.md)\n[again](cycle.md)\n")
    write(root, "lonely.md", "# no links\n")
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    edges = report["edges"]
    ok_edges = [e for e in edges if e["status"] == "ok"]
    for target, entries in report["backlinks"].items():
        expected = [e for e in ok_edges if e["resolved"] == target]
        assert len(entries) == len(expected)
        assert [(x["from"], x["line"], x["kind"], x["raw_target"])
                for x in entries] == [(e["source"], e["line"], e["kind"], e["raw_target"])
                                      for e in expected]
        assert entries == sorted(entries, key=lambda x: (x["from"], x["line"]))
    for source, targets in report["forward"].items():
        expected = [e["resolved"] for e in ok_edges if e["source"] == source]
        assert targets == expected
    assert report["backlinks"]["cycle.md"] == [
        {"from": "cycle.md", "line": 2, "kind": "inline", "raw_target": "cycle.md", "anchor": None},
        {"from": "two.md", "line": 1, "kind": "inline", "raw_target": "cycle.md", "anchor": None},
        {"from": "two.md", "line": 2, "kind": "inline", "raw_target": "cycle.md", "anchor": None},
    ]
    summary = report["summary"]
    assert summary["links"] == len(edges) == 4
    assert summary["resolved"] == 4
    assert summary["backlink_edges"] == sum(len(v) for v in report["backlinks"].values()) == 4
    assert summary["orphans"] == 1


def test_reference_definition_is_not_an_edge(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "t.md", "# T\n")
    write(root, "s.md", "[one][ref] and [ref2][] and [shortcut]\n\n[ref]: t.md\n[ref2]: t.md\n[shortcut]: t.md\n")
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert len(report["edges"]) == 3
    assert all(e["line"] == 1 and e["kind"] == "reference" and e["raw_target"] == "t.md"
               for e in report["edges"])


def test_target_resolution_rules(wg, tmp_path, capsys):
    root = tmp_path / "root"
    write(root, "sub/doc.md", "# doc\n")
    write(root, "sub/README.md", "# readme\n")
    write(root, "sub/My Page.md", "# space\n")
    (tmp_path / "outside.md").write_text("# outside\n", encoding="utf-8")
    write(root, "main.md",
          "[dot](./sub/doc.md)\n"
          "[up](sub/../sub/doc.md)\n"
          "[noext](sub/doc)\n"
          "[dir](sub)\n"
          "[space](sub/My%20Page.md)\n"
          "[bs](sub\\doc.md)\n"
          "[case](SUB/DOC.MD)\n"
          "[out](../outside.md)\n")
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    by_raw = {e["raw_target"]: e for e in report["edges"]}
    expected_ok = {
        "./sub/doc.md": "sub/doc.md",
        "sub/../sub/doc.md": "sub/doc.md",
        "sub/doc": "sub/doc.md",
        "sub": "sub/README.md",
        "sub/My%20Page.md": "sub/My Page.md",
        "sub\\doc.md": "sub/doc.md",
        "SUB/DOC.MD": "sub/doc.md",
    }
    for raw, resolved in expected_ok.items():
        assert by_raw[raw]["status"] == "ok", raw
        assert by_raw[raw]["resolved"] == resolved, raw
    assert by_raw["SUB/DOC.MD"].get("resolved_casefold") is True
    assert "resolved_casefold" not in by_raw["./sub/doc.md"]
    assert by_raw["../outside.md"]["status"] == "broken"
    assert by_raw["../outside.md"]["resolved"] is None
    assert any(b["raw_target"] == "../outside.md" for b in report["broken"])
    assert "outside.md" not in report["backlinks"]


def test_check_anchors_github_slugs(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "h.md", "# 第一章 介绍\n\n## 重复\n\n## 重复\n\n# Hello, World!\n")
    write(root, "s.md",
          "[a](h.md#第一章-介绍)\n"
          "[b](h.md#重复-1)\n"
          "[c](h.md#hello-world)\n"
          "[d](h.md#不存在)\n")
    assert wg.main([str(root), "--check-anchors"]) == 0
    capsys.readouterr()
    report = read_report(root)
    statuses = {e["raw_target"]: e["status"] for e in report["edges"]}
    assert statuses["h.md#第一章-介绍"] == "ok"
    assert statuses["h.md#重复-1"] == "ok"
    assert statuses["h.md#hello-world"] == "ok"
    assert statuses["h.md#不存在"] == "anchor_missing"
    assert report["summary"]["broken"] == 1
    assert len(report["backlinks"]["h.md"]) == 3
    assert report["broken"][0]["reason"] == "anchor_missing"
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report2 = read_report(root)
    assert all(e["status"] == "ok" for e in report2["edges"])


def test_code_blocks_and_switches(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "t.md", "# t\n")
    write(root, "Wiki.md", "# w\n")
    write(root, "s.md",
          "# S\n"
          "```md\n"
          "[fake](t.md)\n"
          "```\n"
          "inline `[fake2](t.md)` end\n"
          "[[Wiki]]\n"
          "<a href=\"t.md\">z</a>\n"
          "<https://e.com>\n")
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert [e["raw_target"] for e in report["edges"]] == ["Wiki", "t.md"]

    assert wg.main([str(root), "--include-code"]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert [e["raw_target"] for e in report["edges"]] == [
        "t.md", "t.md", "Wiki", "t.md"]
    assert report["edges"][0]["line"] == 3
    assert report["edges"][1]["line"] == 5

    assert wg.main([str(root), "--no-wikilinks"]) == 0
    capsys.readouterr()
    assert [e["raw_target"] for e in read_report(root)["edges"]] == ["t.md"]

    assert wg.main([str(root), "--no-html-links"]) == 0
    capsys.readouterr()
    assert [e["raw_target"] for e in read_report(root)["edges"]] == ["Wiki"]

    assert wg.main([str(root), "--include-external"]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert len(report["edges"]) == 3
    external = [e for e in report["edges"] if e["status"] == "external"]
    assert len(external) == 1
    assert external[0]["kind"] == "autolink"
    assert external[0]["raw_target"] == "https://e.com"
    assert report["summary"]["external"] == 1


def test_html_autolink_disabled_but_html_links_kept(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "t.md", "# t\n")
    write(root, "s.md", "<a href=\"t.md\">x</a>\n<https://e.com>\n")
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert len(report["edges"]) == 1
    assert report["edges"][0]["kind"] == "html"
    assert report["summary"]["external"] == 0


def test_output_formats_dot_and_custom_paths(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "中文.md", "# 中文\n")
    write(root, "a.md", "[中](中文.md)\n[坏](we\"ird.md)\n[ext](https://example.com)\n")
    assert wg.main([str(root), "--include-external"]) == 0
    capsys.readouterr()
    out_dir = root / "_wiki_graph"
    assert (out_dir / "backlinks.json").is_file()
    dot = (out_dir / "graph.dot").read_text(encoding="utf-8")
    assert dot.startswith("digraph wiki_graph {")
    assert '"a.md" -> "中文.md";' in dot
    assert 'we\\"ird.md' in dot
    assert "[style=dashed, color=red]" in dot
    assert '"a.md" -> "https://example.com";' in dot

    assert wg.main([str(root), "--format", "dot"]) == 0
    capsys.readouterr()
    (out_dir / "backlinks.json").unlink()
    assert wg.main([str(root), "--format", "dot"]) == 0
    capsys.readouterr()
    assert (out_dir / "graph.dot").is_file()
    assert not (out_dir / "backlinks.json").exists()

    jp = tmp_path / "custom/sub/r.json"
    dp = tmp_path / "custom/sub/r.dot"
    assert wg.main([str(root), "-o", str(jp), "--dot", str(dp)]) == 0
    capsys.readouterr()
    assert jp.is_file() and dp.is_file()
    assert json.loads(jp.read_text(encoding="utf-8"))["summary"]["links"] == 2


def test_out_dash_stdout_single_line_json(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "a.md", "[b](b.md)\n")
    write(root, "b.md", "# b\n")
    assert wg.main([str(root), "--out", "-", "--json"]) == 0
    captured = capsys.readouterr()
    lines = [ln for ln in captured.out.splitlines() if ln.strip()]
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["summary"]["links"] == 1
    assert "文档" in captured.err
    assert not (root / "_wiki_graph").exists()


def test_repeat_run_deterministic_and_input_untouched(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    src = write(root, "a.md", "[b](b.md)\n")
    write(root, "b.md", "# b\n")
    before = src.read_bytes()
    assert wg.main([str(root), "--out", str(tmp_path / "o1")]) == 0
    assert wg.main([str(root), "--out", str(tmp_path / "o2")]) == 0
    capsys.readouterr()
    r1 = json.loads((tmp_path / "o1/backlinks.json").read_text(encoding="utf-8"))
    r2 = json.loads((tmp_path / "o2/backlinks.json").read_text(encoding="utf-8"))
    r1.pop("generated")
    r2.pop("generated")
    assert r1 == r2
    dot1 = (tmp_path / "o1/graph.dot").read_text(encoding="utf-8")
    dot2 = (tmp_path / "o2/graph.dot").read_text(encoding="utf-8")
    assert dot1 == dot2
    assert src.read_bytes() == before


def test_empty_dir_and_no_links(wg, tmp_path, capsys):
    root = tmp_path / "empty"
    root.mkdir()
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert report["docs"] == 0
    assert report["edges"] == []
    assert report["backlinks"] == {}
    assert report["summary"]["docs"] == 0
    dot = (root / "_wiki_graph/graph.dot").read_text(encoding="utf-8")
    assert "digraph wiki_graph" in dot and "->" not in dot

    write(root, "note.md", "# note\n\nplain text\n")
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert report["docs"] == 1 and report["edges"] == []
    assert report["summary"]["orphans"] == 1


def test_error_missing_dir_file_and_invalid_args(wg, tmp_path, capsys):
    missing = tmp_path / "nope"
    assert wg.main([str(missing)]) == 1
    err = capsys.readouterr().err
    assert "目录不存在" in err
    assert not missing.exists()

    plain = tmp_path / "plain.md"
    plain.write_text("# x\n", encoding="utf-8")
    assert wg.main([str(plain)]) == 1
    assert "不是目录" in capsys.readouterr().err

    root = tmp_path / "kb"
    write(root, "a.md", "# a\n")
    assert wg.main([str(root), "--format", "xml"]) == 1
    err = capsys.readouterr().err
    assert "非法的 --format" in err
    assert not (root / "_wiki_graph").exists()

    assert wg.main([str(root), "--ext", "md"]) == 1
    assert "非法的 --ext" in capsys.readouterr().err
    assert not (root / "_wiki_graph").exists()


def test_error_output_path_conflicts(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "a.md", "# a\n")
    as_file = tmp_path / "occupied"
    as_file.write_text("x", encoding="utf-8")
    assert wg.main([str(root), "--out", str(as_file)]) == 1
    assert "普通文件" in capsys.readouterr().err
    assert as_file.read_text(encoding="utf-8") == "x"
    assert not (root / "_wiki_graph").exists()

    out_dir = tmp_path / "odir"
    out_dir.mkdir()
    assert wg.main([str(root), "-o", str(out_dir)]) == 1
    assert "指向目录" in capsys.readouterr().err
    assert not (root / "_wiki_graph").exists()

    assert wg.main([str(root), "--dot", str(out_dir)]) == 1
    assert "指向目录" in capsys.readouterr().err
    assert not (root / "_wiki_graph").exists()


def test_non_utf8_skipped_and_bom_and_crlf(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    root.mkdir()
    (root / "bad.md").write_bytes(b"\xff\xfe\x00broken")
    write(root, "good.md", "# good\n")
    (root / "bom.md").write_bytes(b"\xef\xbb\xbf# bom\r\n\r\n[g](good.md)\r\n")
    (root / "empty.md").write_bytes(b"")
    assert wg.main([str(root)]) == 0
    captured = capsys.readouterr()
    assert "非 UTF-8" in captured.err and "bad.md" in captured.err
    report = read_report(root)
    assert report["docs"] == 3
    assert len(report["edges"]) == 1
    edge = report["edges"][0]
    assert edge["source"] == "bom.md" and edge["line"] == 3
    assert edge["raw_target"] == "good.md"


def test_ignore_ext_recursive_and_underscore_dirs(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "a.md", "[b](b.md)\n[c](c.markdown)\n[d](sub/d.md)\n[e](_skip/e.md)\n")
    write(root, "b.md", "# b\n")
    write(root, "c.markdown", "# c\n")
    write(root, "sub/d.md", "# d\n")
    write(root, "_skip/e.md", "# e\n")
    write(root, "skipme.md", "# skip\n")
    assert wg.main([str(root), "--ignore", "skip*.md"]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert report["docs"] == 4
    assert [e["raw_target"] for e in report["edges"]] == [
        "b.md", "c.markdown", "sub/d.md", "_skip/e.md"]
    assert report["edges"][-1]["status"] == "ok"
    assert report["edges"][-1]["resolved"] == "_skip/e.md"

    assert wg.main([str(root), "--no-recursive"]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert "sub/d.md" not in report["forward"]
    assert report["docs"] == 4

    assert wg.main([str(root), "--ext", ".markdown"]) == 0
    capsys.readouterr()
    report = read_report(root)
    assert report["docs"] == 1 and report["forward"].get("c.markdown") == []


def test_unicode_emoji_and_nested_dirs(wg, tmp_path, capsys):
    root = tmp_path / "kb"
    write(root, "子目录/😀 空格.md", "# emoji\n")
    write(root, "index.md", "[e](%E5%AD%90%E7%9B%AE%E5%BD%95/%F0%9F%98%80%20%E7%A9%BA%E6%A0%BC.md)\n")
    assert wg.main([str(root)]) == 0
    capsys.readouterr()
    report = read_report(root)
    edge = report["edges"][0]
    assert edge["status"] == "ok"
    assert edge["resolved"] == "子目录/😀 空格.md"
    assert report["backlinks"]["子目录/😀 空格.md"][0]["from"] == "index.md"
