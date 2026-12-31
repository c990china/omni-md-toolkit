# -*- coding: utf-8 -*-
"""术语表一致性检查（glossary_check）：解析、边界、代码保护、幂等写回。"""
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "glossary_check.py"


def run_gc(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def json_run(*args):
    r = run_gc(*args, "--json")
    lines = r.stdout.splitlines()
    assert len(lines) == 1, r.stdout
    return r, json.loads(lines[0])


def std_glossary(tmp_path, terms, name="terms.json"):
    return write_json(tmp_path / name, {"terms": terms})


# ---------------------------------------------------------------- 术语表格式与匹配

def test_json_standard_variants_reported_aliases_ignored(tmp_path):
    g = std_glossary(tmp_path, [{
        "canonical": "Markdown",
        "variants": ["markdown", "MARKDOWN"],
        "aliases": ["md", "MD"],
    }])
    md = tmp_path / "a.md"
    md.write_text("markdown 和 MD 以及 MARKDOWN。\n", encoding="utf-8")
    r, data = json_run(g, md)
    assert r.returncode == 0
    occs = data["files"][0]["occurrences"]
    assert [o["variant"] for o in occs] == ["markdown", "MARKDOWN"]
    assert all(o["canonical"] == "Markdown" and o["term"] == "Markdown" for o in occs)
    assert [o["line"] for o in occs] == [1, 1]
    assert [o["column"] for o in occs] == [1, 18]
    assert data["scanned"] == 1 and data["inconsistent_files"] == 1 and data["occurrences"] == 2


def test_json_shorthand_format(tmp_path):
    g = write_json(tmp_path / "short.json", {"Markdown": ["markdown"]})
    md = tmp_path / "a.md"
    md.write_text("use markdown here\n", encoding="utf-8")
    r, data = json_run(g, md)
    assert r.returncode == 0 and data["occurrences"] == 1
    assert data["files"][0]["occurrences"][0]["canonical"] == "Markdown"


def test_csv_with_and_without_header_and_tsv(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("markdown 与 Python。\n", encoding="utf-8")

    g_csv = tmp_path / "terms.csv"
    g_csv.write_text("canonical,v1,v2\nMarkdown,markdown,MARKDOWN\n", encoding="utf-8")
    r, data = json_run(g_csv, md)
    assert r.returncode == 0 and data["occurrences"] == 1

    g_csv2 = tmp_path / "plain.csv"
    g_csv2.write_text("Markdown,markdown\n", encoding="utf-8")
    r, data = json_run(g_csv2, md)
    assert r.returncode == 0 and data["occurrences"] == 1

    g_tsv = tmp_path / "terms.tsv"
    g_tsv.write_text("Markdown\tmarkdown\nPython\tpython\n", encoding="utf-8")
    md2 = tmp_path / "b.md"
    md2.write_text("markdown 和 python\n", encoding="utf-8")
    r, data = json_run(g_tsv, md2)
    assert r.returncode == 0 and data["occurrences"] == 2


def test_ascii_word_boundary_protection_and_cjk_literal(tmp_path):
    g = std_glossary(tmp_path, [
        {"canonical": "Markdown", "variants": ["markdown"]},
        {"canonical": "人工智能", "variants": ["人工智慧"]},
    ])
    md = tmp_path / "a.md"
    md.write_text("markdown-it my_markdown_var premarkdown\nmarkdown.\n人工智慧很强\n", encoding="utf-8")
    r, data = json_run(g, md)
    assert r.returncode == 0
    occs = data["files"][0]["occurrences"]
    assert [o["variant"] for o in occs] == ["markdown", "人工智慧"]
    assert occs[1]["line"] == 3 and occs[1]["column"] == 1


def test_ignore_case_only_affects_ascii_variants(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "API", "variants": ["api"]}])
    md = tmp_path / "a.md"
    md.write_text("api Api API\n", encoding="utf-8")
    r, data = json_run(g, md)
    assert r.returncode == 0 and data["occurrences"] == 1

    r, data = json_run(g, md, "--ignore-case")
    assert r.returncode == 0 and data["occurrences"] == 2

    r = run_gc(g, md, "--ignore-case", "--apply")
    assert r.returncode == 0
    assert md.read_text(encoding="utf-8") == "API API API\n"

    r, data = json_run(g, md, "--ignore-case", "--apply")
    assert r.returncode == 0 and data["occurrences"] == 0 and data["backup"] is None


def test_overlapping_variants_longest_first(tmp_path):
    g = std_glossary(tmp_path, [
        {"canonical": "Carbon", "variants": ["C"]},
        {"canonical": "C Plus Plus", "variants": ["C++"]},
    ])
    md = tmp_path / "a.md"
    md.write_text("C++ and C\n", encoding="utf-8")
    r, data = json_run(g, md)
    assert r.returncode == 0
    occs = data["files"][0]["occurrences"]
    assert [o["variant"] for o in occs] == ["C++", "C"]
    assert [o["canonical"] for o in occs] == ["C Plus Plus", "Carbon"]


def test_regex_metacharacters_are_literal(tmp_path):
    g = std_glossary(tmp_path, [{
        "canonical": "Version One",
        "variants": ["v1.0", "(beta)", "a*b"],
    }])
    md = tmp_path / "a.md"
    md.write_text("v1x0 (beta) aXb a*b v1.0\n", encoding="utf-8")
    r, data = json_run(g, md)
    assert r.returncode == 0
    variants = [o["variant"] for o in data["files"][0]["occurrences"]]
    assert variants == ["(beta)", "a*b", "v1.0"]


def test_variant_conflict_and_canonical_self_variant_errors(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("x\n", encoding="utf-8")

    conflict = tmp_path / "conflict.json"
    conflict.write_text(json.dumps({"terms": [
        {"canonical": "One", "variants": ["x"]},
        {"canonical": "Two", "variants": ["x"]},
    ]}), encoding="utf-8")
    r = run_gc(conflict, md)
    assert r.returncode == 1 and "冲突" in r.stderr and "Traceback" not in r.stderr

    same = tmp_path / "same.json"
    same.write_text(json.dumps({"terms": [
        {"canonical": "Same", "variants": ["Same"]},
    ]}), encoding="utf-8")
    r = run_gc(same, md)
    assert r.returncode == 1 and "相同" in r.stderr


def test_single_round_replacement_does_not_chain(tmp_path):
    g = std_glossary(tmp_path, [
        {"canonical": "Markdown", "variants": ["md"]},
        {"canonical": "Markdown V2", "variants": ["Markdown"]},
    ])
    md = tmp_path / "a.md"
    md.write_text("md\n", encoding="utf-8")
    r, data = json_run(g, md, "--apply")
    assert r.returncode == 0 and data["occurrences"] == 1
    assert md.read_text(encoding="utf-8") == "Markdown\n"


# ---------------------------------------------------------------- 代码保护

def test_fenced_code_blocks_skipped_including_unclosed(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    lines = [
        "正文 markdown 一",
        "",
        "```python",
        "# markdown in fence",
        "markdown = 1",
        "```",
        "",
        "~~~text",
        "markdown tilde",
        "~~~",
        "",
        "```",
        "markdown unclosed",
    ]
    md = tmp_path / "a.md"
    original = "\n".join(lines) + "\n"
    md.write_text(original, encoding="utf-8")

    r, data = json_run(g, md)
    assert r.returncode == 0 and data["occurrences"] == 1
    occ = data["files"][0]["occurrences"][0]
    assert occ["line"] == 1 and occ["variant"] == "markdown"

    r = run_gc(g, md, "--apply")
    assert r.returncode == 0
    expected_lines = list(lines)
    expected_lines[0] = "正文 Markdown 一"
    assert md.read_text(encoding="utf-8") == "\n".join(expected_lines) + "\n"


def test_inline_code_backticks_skipped_and_preserved(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    md.write_text("正文 markdown 与 `markdown` 和 ``code markdown`` 完\n", encoding="utf-8")

    r, data = json_run(g, md)
    assert r.returncode == 0 and data["occurrences"] == 1
    assert data["files"][0]["occurrences"][0]["column"] == 4

    r = run_gc(g, md, "--apply")
    assert r.returncode == 0
    assert md.read_text(encoding="utf-8") == "正文 Markdown 与 `markdown` 和 ``code markdown`` 完\n"


def test_include_code_checks_fences_and_inline_code(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    md.write_text("正文 markdown\n```\nmarkdown in fence\n```\n`markdown`\n", encoding="utf-8")

    default_r, default_data = json_run(g, md)
    assert default_r.returncode == 0 and default_data["occurrences"] == 1

    r, data = json_run(g, md, "--include-code")
    assert r.returncode == 0 and data["occurrences"] == 3


def test_frontmatter_skipped_by_default_and_include_frontmatter(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    content = (
        "---\n"
        "title: markdown guide\n"
        "tags:\n"
        "  - markdown\n"
        "---\n"
        "正文 markdown\n"
    )
    md.write_text(content, encoding="utf-8")

    r, data = json_run(g, md)
    assert r.returncode == 0 and data["occurrences"] == 1
    assert data["files"][0]["occurrences"][0]["line"] == 6

    r, data = json_run(g, md, "--include-frontmatter")
    assert r.returncode == 0 and data["occurrences"] == 3
    assert [o["line"] for o in data["files"][0]["occurrences"]] == [2, 4, 6]

    r = run_gc(g, md, "--apply")
    assert r.returncode == 0
    assert md.read_text(encoding="utf-8") == content.replace("正文 markdown", "正文 Markdown")


# ---------------------------------------------------------------- --apply 幂等与备份

def test_dry_run_leaves_bytes_unchanged(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    original = "正文 markdown\n".encode("utf-8")
    md.write_bytes(original)

    r = run_gc(g, md)
    assert r.returncode == 0
    assert md.read_bytes() == original


def test_apply_preserves_crlf_chinese_no_bom_and_backup_bytes(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "中文 文件.md"
    original = "# 标题\r\n\r\n这是 markdown 文档。\r\n".encode("utf-8")
    md.write_bytes(original)

    r, data = json_run(g, md, "--apply")
    assert r.returncode == 0 and data["applied"] is True and data["occurrences"] == 1
    new = md.read_bytes()
    assert new == "# 标题\r\n\r\n这是 Markdown 文档。\r\n".encode("utf-8")
    assert not new.startswith(b"\xef\xbb\xbf")

    backup_root = Path(data["backup"])
    assert backup_root.is_dir()
    backed = list(backup_root.rglob("*.md"))
    assert len(backed) == 1 and backed[0].read_bytes() == original


def test_apply_strips_bom_on_write(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "bom.md"
    md.write_bytes(b"\xef\xbb\xbfmarkdown\n")
    r = run_gc(g, md, "--apply")
    assert r.returncode == 0
    assert md.read_bytes() == b"Markdown\n"


def test_second_apply_is_idempotent_no_new_backup(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    md.write_text("正文 markdown\n", encoding="utf-8")

    r, first = json_run(g, md, "--apply")
    assert r.returncode == 0 and first["occurrences"] == 1
    backup_root = Path(first["backup"])
    backup_dirs_before = sorted(p.name for p in backup_root.parent.iterdir())
    after_first = md.read_bytes()

    r, second = json_run(g, md, "--apply")
    assert r.returncode == 0
    assert second["occurrences"] == 0 and second["files"] == []
    assert second["backup"] is None and second["applied"] is True
    assert md.read_bytes() == after_first
    backup_dirs_after = sorted(p.name for p in backup_root.parent.iterdir())
    assert backup_dirs_after == backup_dirs_before


def test_custom_backup_and_no_backup(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    md.write_text("markdown\n", encoding="utf-8")

    custom = tmp_path / "my_backup"
    original = md.read_bytes()
    r, data = json_run(g, md, "--apply", "--backup", custom)
    assert r.returncode == 0 and Path(data["backup"]) == custom
    assert (custom / "a.md").read_bytes() == original

    md2 = tmp_path / "b.md"
    md2.write_text("markdown\n", encoding="utf-8")
    r, data = json_run(g, md2, "--apply", "--no-backup")
    assert r.returncode == 0 and data["backup"] is None
    assert not (tmp_path / "_glossary_check_backup").exists()


# ---------------------------------------------------------------- --check / 输出

def test_check_exit_codes(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    md.write_text("markdown\n", encoding="utf-8")

    r, data = json_run(g, md, "--check")
    assert r.returncode == 2 and data["occurrences"] == 1
    assert md.read_text(encoding="utf-8") == "markdown\n"

    r, data = json_run(g, md, "--apply", "--check")
    assert r.returncode == 0 and data["occurrences"] == 1
    assert md.read_text(encoding="utf-8") == "Markdown\n"

    r, data = json_run(g, md, "--check")
    assert r.returncode == 0 and data["occurrences"] == 0


def test_json_single_line_report_same_and_human_output(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    md.write_text("markdown\n", encoding="utf-8")
    report = tmp_path / "report.json"
    r, data = json_run(g, md, "--report", report)
    assert r.returncode == 0 and r.stderr.strip()
    assert json.loads(report.read_text(encoding="utf-8")) == data

    human = run_gc(g, md)
    assert human.returncode == 0
    assert "markdown -> Markdown" in human.stdout and "a.md" in human.stdout


# ---------------------------------------------------------------- 目录扫描与过滤

def make_tree(tmp_path):
    root = tmp_path / "docs"
    (root / "sub").mkdir(parents=True)
    (root / "ignored").mkdir()
    (root / "_private").mkdir()
    (root / "_glossary_check_backup" / "old").mkdir(parents=True)
    (root / "a.md").write_text("markdown\n", encoding="utf-8")
    (root / "b.markdown").write_text("markdown\n", encoding="utf-8")
    (root / "sub" / "c.md").write_text("markdown\n", encoding="utf-8")
    (root / "ignored" / "d.md").write_text("markdown\n", encoding="utf-8")
    (root / "_private" / "e.md").write_text("markdown\n", encoding="utf-8")
    (root / "_glossary_check_backup" / "old" / "f.md").write_text("markdown\n", encoding="utf-8")
    return root


def test_directory_non_recursive_and_recursive(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    root = make_tree(tmp_path)

    r, data = json_run(g, root)
    assert r.returncode == 0
    assert sorted(f["path"] for f in data["files"]) == ["a.md", "b.markdown"]
    assert data["scanned"] == 2
    assert "_glossary_check_backup" in data["skipped"]

    r, data = json_run(g, root, "--recursive")
    assert r.returncode == 0
    assert sorted(f["path"] for f in data["files"]) == [
        "a.md", "b.markdown", "ignored/d.md", "sub/c.md"]
    assert data["scanned"] == 4


def test_ext_ignore_and_max_files(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    root = make_tree(tmp_path)

    r, data = json_run(g, root, "--recursive", "--ext", ".md")
    assert r.returncode == 0
    assert sorted(f["path"] for f in data["files"]) == [
        "a.md", "ignored/d.md", "sub/c.md"]

    r, data = json_run(g, root, "--recursive", "--ignore", "sub/*", "--ignore", "ignored")
    assert r.returncode == 0
    assert sorted(f["path"] for f in data["files"]) == ["a.md", "b.markdown"]
    assert "sub/c.md" in data["skipped"] and "ignored" in data["skipped"]

    r = run_gc(g, root, "--recursive", "--max-files", "1", "--apply")
    assert r.returncode == 1 and "上限" in r.stderr
    assert not (root / "_glossary_check_backup" / "__new__").exists()
    backup_dirs_before = sorted((root / "_glossary_check_backup").iterdir())
    r = run_gc(g, root, "--recursive", "--max-files", "1")
    assert r.returncode == 1
    assert sorted((root / "_glossary_check_backup").iterdir()) == backup_dirs_before

    r = run_gc(g, root, "--max-files", "0")
    assert r.returncode == 1 and "正整数" in r.stderr
    r = run_gc(g, root, "--max-files", "-2")
    assert r.returncode == 1 and "正整数" in r.stderr


def test_apply_recursive_preserves_relative_backup_structure(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    root = make_tree(tmp_path)
    c_bytes = (root / "sub" / "c.md").read_bytes()
    a_bytes = (root / "a.md").read_bytes()
    r, data = json_run(g, root, "--recursive", "--apply")
    assert r.returncode == 0 and data["occurrences"] == 4
    backup_root = Path(data["backup"])
    assert (backup_root / "sub" / "c.md").read_bytes() == c_bytes
    assert (backup_root / "a.md").read_bytes() == a_bytes
    assert (root / "sub" / "c.md").read_text(encoding="utf-8") == "Markdown\n"

    r, second = json_run(g, root, "--recursive", "--apply")
    assert r.returncode == 0 and second["occurrences"] == 0
    assert second["backup"] is None


# ---------------------------------------------------------------- 错误与空输入

def test_missing_glossary_and_bad_glossaries_clean_errors(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("markdown\n", encoding="utf-8")

    r = run_gc(tmp_path / "missing.json", md)
    assert r.returncode == 1 and "不存在" in r.stderr and "Traceback" not in r.stderr

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    r = run_gc(bad_json, md)
    assert r.returncode == 1 and "JSON" in r.stderr and "Traceback" not in r.stderr

    csv_short = tmp_path / "short.csv"
    csv_short.write_text("Markdown\n", encoding="utf-8")
    r = run_gc(csv_short, md)
    assert r.returncode == 1 and "列数不足" in r.stderr

    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"terms": []}), encoding="utf-8")
    r = run_gc(empty, md)
    assert r.returncode == 1 and "为空" in r.stderr and "Traceback" not in r.stderr

    no_canon = tmp_path / "nocanon.json"
    no_canon.write_text(json.dumps({"terms": [{"canonical": "", "variants": ["x"]}]}), encoding="utf-8")
    r = run_gc(no_canon, md)
    assert r.returncode == 1 and "canonical" in r.stderr


def test_missing_or_invalid_input_path_errors(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    r = run_gc(g, tmp_path / "missing.md")
    assert r.returncode == 1 and "不存在" in r.stderr and "Traceback" not in r.stderr

    txt = tmp_path / "a.txt"
    txt.write_text("markdown\n", encoding="utf-8")
    r = run_gc(g, txt)
    assert r.returncode == 1 and "不是 .md" in r.stderr


def test_backup_path_is_existing_file_errors_without_write(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    md = tmp_path / "a.md"
    md.write_text("markdown\n", encoding="utf-8")
    blocker = tmp_path / "blocker"
    blocker.write_text("file", encoding="utf-8")

    r = run_gc(g, md, "--apply", "--backup", blocker)
    assert r.returncode == 1 and "普通文件" in r.stderr and "Traceback" not in r.stderr
    assert md.read_text(encoding="utf-8") == "markdown\n"
    assert not (tmp_path / "_glossary_check_backup").exists()


def test_non_utf8_markdown_errors_zero_write(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    good = tmp_path / "good.md"
    good.write_text("markdown\n", encoding="utf-8")
    bad = tmp_path / "bad.md"
    payload = b"\xff\xfe markdown"
    bad.write_bytes(payload)

    r = run_gc(g, tmp_path, "--apply")
    assert r.returncode == 1 and "UTF-8" in r.stderr and "Traceback" not in r.stderr
    assert bad.read_bytes() == payload
    assert good.read_text(encoding="utf-8") == "markdown\n"
    assert not (tmp_path / "_glossary_check_backup").exists()


def test_empty_directory_and_empty_file(tmp_path):
    g = std_glossary(tmp_path, [{"canonical": "Markdown", "variants": ["markdown"]}])
    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    r, data = json_run(g, empty_dir)
    assert r.returncode == 0
    assert data["scanned"] == 0 and data["files"] == [] and data["occurrences"] == 0

    empty_md = tmp_path / "empty.md"
    empty_md.write_text("", encoding="utf-8")
    r, data = json_run(g, empty_md, "--apply")
    assert r.returncode == 0 and data["scanned"] == 1 and data["occurrences"] == 0
    assert data["backup"] is None and empty_md.read_bytes() == b""
