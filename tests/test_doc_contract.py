# -*- coding: utf-8 -*-
"""doc_contract：契约驱动的章节结构 / 标题层级 / frontmatter / 正文字数合规检查。"""
import json

import pytest

from conftest import load_script


def _mod():
    return load_script("doc_contract")


def _write_contract(tmp_path, **overrides):
    data = {
        "name": "api-doc",
        "version": 1,
        "h1": {"required": True, "single": True},
        "sections": [
            {"title": "概述", "level": 2, "required": True, "pattern": "^概述$", "min_chars": 0},
        ],
        "require_order": False,
        "max_heading_jump": 1,
        "max_heading_level": 6,
        "forbid_empty_sections": False,
        "required_frontmatter": [],
        "min_body_chars": 0,
    }
    data.update(overrides)
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _write_md(tmp_path, name, content, encoding="utf-8"):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding=encoding)
    return path


def _run(capsys, *args):
    rc = _mod().main([str(arg) for arg in args])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _report(out):
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 1
    return json.loads(lines[0])


def _codes(report):
    return [v["code"] for v in report["violations"]]


# ---------------------------------------------------------------- 核心验收：缺章节 / 越级标题

def test_missing_section_reports_and_strict_exits_nonzero(tmp_path, capsys):
    contract = _write_contract(tmp_path)
    md = _write_md(tmp_path, "doc.md", "# 标题\n\n## 背景\n\n正文内容。\n")
    rc, out, err = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 2
    report = _report(out)
    missing = [v for v in report["violations"] if v["code"] == "missing_section"]
    assert len(missing) == 1
    assert missing[0]["line"] == 0
    assert missing[0]["level"] == "error"
    assert missing[0]["path"] == "doc.md"
    assert report["compliant"] is False
    assert report["summary"]["error"] >= 1
    assert "missing_section" in err


def test_missing_section_fixed_makes_strict_pass(tmp_path, capsys):
    contract = _write_contract(tmp_path)
    md = _write_md(tmp_path, "doc.md", "# 标题\n\n## 概述\n\n这里是足够的说明正文。\n")
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 0
    report = _report(out)
    assert report["violations"] == []
    assert report["compliant"] is True
    assert report["docs"][0]["ok"] is True


@pytest.mark.parametrize(
    "text,expected_line",
    [
        ("# 标题\n\n### 跳过二级\n\n正文。\n", 3),
        ("# 标题\n\n## 二级\n\n#### 跳过三级\n\n正文。\n", 5),
    ],
)
def test_heading_jump_h1_to_h3_and_h2_to_h4(tmp_path, capsys, text, expected_line):
    contract = _write_contract(tmp_path, sections=[])
    md = _write_md(tmp_path, "jump.md", text)
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 2
    report = _report(out)
    jumps = [v for v in report["violations"] if v["code"] == "heading_jump"]
    assert len(jumps) == 1
    assert jumps[0]["line"] == expected_line
    assert jumps[0]["level"] == "error"


def test_valid_continuous_levels_have_no_heading_jump(tmp_path, capsys):
    contract = _write_contract(tmp_path, sections=[])
    md = _write_md(tmp_path, "ok.md", "# H1\n\n## H2\n\n### H3\n\n#### H4\n\n正文。\n")
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 0
    assert _codes(_report(out)) == []


def test_heading_level_over_max_reports_heading_jump(tmp_path, capsys):
    contract = _write_contract(tmp_path, sections=[], max_heading_level=3)
    md = _write_md(tmp_path, "deep.md", "# H1\n\n## H2\n\n### H3\n\n#### H4\n")
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 2
    jumps = [v for v in _report(out)["violations"] if v["code"] == "heading_jump"]
    assert len(jumps) == 1 and jumps[0]["line"] == 7


# ---------------------------------------------------------------- 各违规码与行号 / 级别

def test_missing_h1_and_duplicate_h1(tmp_path, capsys):
    contract = _write_contract(tmp_path, sections=[])
    without_h1 = _write_md(tmp_path, "noh1.md", "## 小节\n\n正文。\n")
    rc, out, _ = _run(capsys, contract, without_h1, "--json")
    assert rc == 0
    report = _report(out)
    v = [item for item in report["violations"] if item["code"] == "missing_h1"][0]
    assert (v["line"], v["level"]) == (0, "error")
    assert report["compliant"] is False

    dup = _write_md(tmp_path, "dup.md", "# 第一个\n\n正文。\n\n# 第二个\n")
    rc, out, _ = _run(capsys, contract, dup, "--json")
    report = _report(out)
    v = [item for item in report["violations"] if item["code"] == "duplicate_h1"][0]
    assert (v["line"], v["level"]) == (5, "error")


def test_section_order_violation_line_and_level(tmp_path, capsys):
    contract = _write_contract(
        tmp_path,
        sections=[
            {"title": "概述", "level": 2, "required": True},
            {"title": "安装", "level": 2, "required": True},
        ],
        require_order=True,
    )
    md = _write_md(tmp_path, "order.md", "# 标题\n\n## 安装\n\n说明。\n\n## 概述\n\n说明。\n")
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 2
    report = _report(out)
    order = [v for v in report["violations"] if v["code"] == "section_order"]
    assert len(order) == 1
    assert order[0]["line"] == 3
    assert order[0]["level"] == "error"
    assert "概述" in order[0]["expected"] and "安装" in order[0]["expected"]


def test_section_order_respected_has_no_violation(tmp_path, capsys):
    contract = _write_contract(
        tmp_path,
        sections=[
            {"title": "概述", "level": 2, "required": True},
            {"title": "安装", "level": 2, "required": True},
        ],
        require_order=True,
    )
    md = _write_md(tmp_path, "order.md", "# 标题\n\n## 概述\n\n说明。\n\n## 安装\n\n说明。\n")
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 0 and _report(out)["violations"] == []


def test_empty_section_and_min_chars_warnings(tmp_path, capsys):
    contract = _write_contract(
        tmp_path,
        sections=[
            {"title": "概述", "level": 2, "required": True, "min_chars": 5},
            {"title": "安装", "level": 2, "required": True},
        ],
        forbid_empty_sections=True,
    )
    md = _write_md(tmp_path, "empty.md", "# 标题\n\n## 概述\n\n## 安装\n\n短\n")
    rc, out, _ = _run(capsys, contract, md, "--json")
    assert rc == 0
    report = _report(out)
    empty = [v for v in report["violations"] if v["code"] == "empty_section"]
    assert [(v["line"], v["level"]) for v in empty] == [(3, "warning")]
    min_chars = [v for v in report["violations"] if v["code"] == "min_chars"]
    assert len(min_chars) == 1
    assert (min_chars[0]["line"], min_chars[0]["level"]) == (3, "warning")
    assert min_chars[0]["actual"] == "0 字符"


def test_min_chars_uses_body_until_next_same_or_higher_heading(tmp_path, capsys):
    contract = _write_contract(
        tmp_path,
        sections=[{"title": "概述", "level": 2, "required": True, "min_chars": 5}],
    )
    md = _write_md(tmp_path, "chars.md", "# 标题\n\n## 概述\n\n### 子节\n\n这里有足够多的文字\n")
    rc, out, _ = _run(capsys, contract, md, "--json")
    assert rc == 0
    assert "min_chars" not in _codes(_report(out))


def test_frontmatter_missing_quoted_and_simple_list(tmp_path, capsys):
    contract = _write_contract(
        tmp_path,
        sections=[],
        required_frontmatter=["title", "version", "tags"],
    )
    md = _write_md(
        tmp_path,
        "fm.md",
        '---\ntitle: "我的文档"\nversion: \'\'\ntags:\n  - a\n  - b\n---\n# 标题\n\n正文。\n',
    )
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 2
    report = _report(out)
    missing = [v for v in report["violations"] if v["code"] == "frontmatter_missing"]
    assert len(missing) == 1
    assert missing[0]["line"] == 0 and missing[0]["level"] == "error"
    assert "version" in missing[0]["message"]

    inline = _write_md(
        tmp_path,
        "fm2.md",
        "---\ntitle: 'T'\nversion: 2\ntags: [x, \"y\"]\n---\n# 标题\n\n正文。\n",
    )
    rc, out, _ = _run(capsys, contract, inline, "--json", "--strict")
    assert rc == 0 and _report(out)["violations"] == []


def test_body_too_short_warning_and_fail_on_warning(tmp_path, capsys):
    contract = _write_contract(tmp_path, sections=[], min_body_chars=50)
    md = _write_md(tmp_path, "short.md", "# 标题\n\n太短。\n")
    rc, out, _ = _run(capsys, contract, md, "--json")
    assert rc == 0
    report = _report(out)
    short = [v for v in report["violations"] if v["code"] == "body_too_short"]
    assert len(short) == 1
    assert (short[0]["line"], short[0]["level"]) == (0, "warning")

    rc, _, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 0
    rc, _, _ = _run(capsys, contract, md, "--json", "--fail-on-warning")
    assert rc == 2


# ---------------------------------------------------------------- JSON 输出 / 报告 / 汇总自洽

def test_json_single_line_report_file_and_summary_consistency(tmp_path, capsys):
    contract = _write_contract(
        tmp_path,
        sections=[
            {"title": "概述", "level": 2, "required": True},
            {"title": "安装", "level": 2, "required": True},
        ],
        forbid_empty_sections=True,
    )
    _write_md(tmp_path, "b.md", "# 标题\n\n## 概述\n\n正文。\n\n## 安装\n")
    _write_md(tmp_path, "a.md", "# 标题\n\n## 概述\n\n正文。\n")
    report_file = tmp_path / "nested" / "dir" / "report.json"
    rc, out, err = _run(capsys, contract, tmp_path, "--json", "--report", report_file)
    assert rc == 0
    report = _report(out)
    assert report_file.is_file()
    assert json.loads(report_file.read_text(encoding="utf-8")) == report
    assert report["checked"] == 2
    assert [doc["path"] for doc in report["docs"]] == ["a.md", "b.md"]
    flat = [v for doc in report["docs"] for v in doc["violations"]]
    assert report["violations"] == flat
    assert report["summary"]["error"] == sum(1 for v in flat if v["level"] == "error")
    assert report["summary"]["warning"] == sum(1 for v in flat if v["level"] == "warning")
    assert report["compliant"] == all(doc["ok"] for doc in report["docs"])
    assert report["contract"] == "api-doc"
    assert "汇总" in err


# ---------------------------------------------------------------- 解析边界：围栏 / 行内标记 / frontmatter

def test_fenced_code_and_inline_backticks_not_parsed_as_headings(tmp_path, capsys):
    contract = _write_contract(tmp_path, sections=[])
    md = _write_md(
        tmp_path,
        "fence.md",
        "# 标题\n\n```python\n# 不是标题\n```\n\n~~~\n### 也不是标题\n~~~\n\n"
        "正文里的 `# 行内代码` 不算标题。\n",
    )
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 0
    assert _report(out)["violations"] == []


def test_heading_inline_markup_stripped_for_title_and_pattern(tmp_path, capsys):
    contract = _write_contract(
        tmp_path,
        sections=[
            {"title": "概述 代码 链接", "level": 2, "required": True},
            {"pattern": "^概述.*链接$", "level": 2, "required": True},
        ],
    )
    md = _write_md(
        tmp_path,
        "inline.md",
        "# 标题\n\n## **概述** `代码` [链接](https://example.com)\n\n正文。\n",
    )
    rc, out, _ = _run(capsys, contract, md, "--json", "--strict")
    assert rc == 0
    assert _report(out)["violations"] == []


def test_frontmatter_parser_quotes_and_block_list_directly():
    mod = _mod()
    lines = [
        "---",
        'title: "带 \\"引号\\" 的标题"',
        "authors:",
        "  - 张三",
        "  - '李四'",
        "tags: [a, b]",
        "---",
        "# 正文",
    ]
    fm, body_start = mod.parse_frontmatter(lines)
    assert fm["title"] == '带 "引号" 的标题'
    assert fm["authors"] == ["张三", "李四"]
    assert fm["tags"] == ["a", "b"]
    assert body_start == 7


# ---------------------------------------------------------------- 目录扫描、扩展名、忽略、路径

def test_recursive_non_recursive_ext_ignore_and_single_file(tmp_path, capsys):
    contract = _write_contract(tmp_path, sections=[])
    root = tmp_path / "语料 目录"
    _write_md(root, "a.md", "# A\n\n正文。\n")
    _write_md(root, "sub/b.md", "# B\n\n正文。\n")
    _write_md(root, "sub/c.markdown", "# C\n\n正文。\n")
    _write_md(root, "sub/skip.md", "# Skip\n\n正文。\n")

    rc, out, _ = _run(capsys, contract, root, "--json")
    assert rc == 0
    assert [d["path"] for d in _report(out)["docs"]] == ["a.md"]

    rc, out, _ = _run(capsys, contract, root, "--json", "--recursive", "--ignore", "sub/*")
    assert rc == 0
    assert [d["path"] for d in _report(out)["docs"]] == ["a.md"]

    rc, out, _ = _run(
        capsys, contract, root, "--json", "--recursive", "--ignore", "skip.md", "--ignore", "no-match-*")
    assert rc == 0
    report = _report(out)
    assert [d["path"] for d in report["docs"]] == ["a.md", "sub/b.md", "sub/c.markdown"]

    rc, out, _ = _run(capsys, contract, root, "--json", "--recursive", "--ext", ".markdown")
    assert rc == 0
    assert [d["path"] for d in _report(out)["docs"]] == ["sub/c.markdown"]

    rc, out, _ = _run(capsys, contract, root / "sub" / "b.md", "--json", "--strict")
    assert rc == 0
    report = _report(out)
    assert report["checked"] == 1 and report["docs"][0]["path"] == "b.md"


def test_empty_file_bom_crlf_and_chinese_space_filename(tmp_path, capsys):
    contract_no_sections = _write_contract(tmp_path, sections=[])
    empty = _write_md(tmp_path, "空 文件.md", "")
    rc, out, _ = _run(capsys, contract_no_sections, empty, "--json")
    assert rc == 0
    report = _report(out)
    assert _codes(report) == ["missing_h1"]
    assert report["docs"][0]["path"] == "空 文件.md"

    contract = _write_contract(tmp_path)
    bom_md = tmp_path / "带 BOM.md"
    content = "# 标题\r\n\r\n## 概述\r\n\r\n足够长的正文。\r\n"
    bom_md.write_bytes(b"\xef\xbb\xbf" + content.encode("utf-8"))
    rc, out, _ = _run(capsys, contract, bom_md, "--json", "--strict")
    assert rc == 0
    report = _report(out)
    assert report["violations"] == [] and report["docs"][0]["path"] == "带 BOM.md"


def test_input_md_bytes_unchanged(tmp_path, capsys):
    contract = _write_contract(tmp_path)
    md = _write_md(tmp_path, "doc.md", "# 标题\n\n## 概述\n\n正文。\n")
    before = md.read_bytes()
    rc, _, _ = _run(capsys, contract, md, "--strict", "--json")
    assert rc == 0
    assert md.read_bytes() == before


# ---------------------------------------------------------------- 非法契约 / 路径的错误处理

@pytest.mark.parametrize(
    "raw",
    [
        '{not json',
        '[]',
        '{"name": 1}',
        '{"unknown_field": true}',
        '{"sections": "not-array"}',
        '{"sections": [{"title": "概述", "pattern": "["}]}',
        '{"max_heading_jump": 0}',
        '{"max_heading_level": 9}',
        '{"forbid_empty_sections": "yes"}',
        '{"required_frontmatter": "title"}',
        '{"min_body_chars": -1}',
    ],
)
def test_invalid_contract_clean_error_exit_1_no_report(tmp_path, capsys, raw):
    bad = tmp_path / "bad.json"
    bad.write_text(raw, encoding="utf-8")
    md = _write_md(tmp_path, "doc.md", "# 标题\n\n正文。\n")
    report_file = tmp_path / "report.json"
    rc, out, err = _run(capsys, bad, md, "--json", "--report", report_file)
    assert rc == 1
    assert out.strip() == ""
    assert "Traceback" not in err and "错误" in err
    assert not report_file.exists()


def test_missing_contract_and_missing_path_clean_errors(tmp_path, capsys):
    md = _write_md(tmp_path, "doc.md", "# 标题\n\n正文。\n")
    contract = _write_contract(tmp_path, sections=[])
    rc, _, err = _run(capsys, tmp_path / "missing.json", md)
    assert rc == 1 and "不存在" in err and "Traceback" not in err

    rc, _, err = _run(capsys, contract, tmp_path / "missing.md")
    assert rc == 1 and "不存在" in err and "Traceback" not in err


def test_non_md_input_and_empty_directory_clean_errors(tmp_path, capsys):
    contract = _write_contract(tmp_path, sections=[])
    txt = _write_md(tmp_path, "note.txt", "# 标题\n\n正文。\n")
    rc, _, err = _run(capsys, contract, txt)
    assert rc == 1 and "Markdown" in err and "Traceback" not in err

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    rc, _, err = _run(capsys, contract, empty_dir)
    assert rc == 1 and "为空" in err and "Traceback" not in err

    only_txt = tmp_path / "only_txt"
    only_txt.mkdir()
    _write_md(only_txt, "a.txt", "hello")
    rc, _, err = _run(capsys, contract, only_txt)
    assert rc == 1 and "未找到" in err and "Traceback" not in err


def test_invalid_utf8_md_skipped_with_stderr_warning(tmp_path, capsys):
    contract = _write_contract(tmp_path, sections=[], h1={"required": False, "single": False})
    bad = tmp_path / "bad.md"
    payload = b"\xff\xfe\x00broken"
    bad.write_bytes(payload)
    rc, out, err = _run(capsys, contract, bad, "--json")
    assert rc == 0
    report = _report(out)
    assert report["checked"] == 0
    assert "UTF-8" in err and "Traceback" not in err
    assert bad.read_bytes() == payload
