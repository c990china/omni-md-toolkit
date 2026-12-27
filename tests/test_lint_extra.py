"""md_lint 扩展规则：断链、空章节、重复标题、围栏、占位符、裸 HTML 与 --strict。"""
import json
import sys

import pytest

from conftest import load_script


def _lint(tmp_path, monkeypatch, capsys, text, *extra, name="doc.md"):
    md = tmp_path / name
    md.write_text(text, encoding="utf-8")
    ml = load_script("md_lint")
    monkeypatch.setattr(sys, "argv", ["md_lint", str(md), "--json", *extra])
    rc = ml.main()
    return rc, json.loads(capsys.readouterr().out)[0]


def _codes(report):
    return {f["rule_id"] for f in report["findings"]}


def test_broken_relative_link_is_error(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n参见[另一篇](missing.md)。\n")
    assert rc == 1 and "E-LNK-01" in _codes(rep)


def test_existing_relative_link_and_external_links_are_not_flagged(tmp_path, monkeypatch, capsys):
    (tmp_path / "target.md").write_text("# 目标\n\n正文。\n", encoding="utf-8")
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n[本地](target.md#小节) [外链](https://example.com) "
                    "[邮件](mailto:a@example.com) [锚点](#标题)\n")
    assert rc == 0 and "E-LNK-01" not in _codes(rep)


def test_missing_local_image_is_error(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n![示意图](missing.png)\n")
    assert rc == 1 and "E-IMG-01" in _codes(rep)


def test_existing_local_image_is_not_flagged(tmp_path, monkeypatch, capsys):
    (tmp_path / "pic.png").write_bytes(b"png")
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n![示意图](pic.png)\n")
    assert rc == 0 and "E-IMG-01" not in _codes(rep)


def test_heading_level_skip_is_error(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n### 跳级标题\n\n内容。\n")
    assert rc == 1 and "E-STR-02" in _codes(rep)


def test_sequential_heading_levels_are_not_flagged(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n正文。\n\n## 二级\n\n内容。\n\n### 三级\n\n内容。\n")
    assert rc == 0 and "E-STR-02" not in _codes(rep)


def test_table_column_mismatch_is_error(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n| 甲 | 乙 |\n| --- | --- |\n| 1 |\n")
    assert rc == 1 and "E-TBL-02" in _codes(rep)


def test_consistent_table_columns_are_not_flagged(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n| 甲 | 乙 |\n| --- | --- |\n| 1 | 2 |\n")
    assert rc == 0 and "E-TBL-02" not in _codes(rep)


def test_empty_section_warns(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n正文。\n\n## 空节\n\n## 有内容\n\n内容。\n")
    assert rc == 0 and "W-STR-06" in _codes(rep)


def test_section_with_content_is_not_flagged(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n正文。\n\n## 小节\n\n小节正文。\n")
    assert rc == 0 and "W-STR-06" not in _codes(rep)


def test_duplicate_same_level_heading_warns(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n## 小结\n\n内容一。\n\n## 小结\n\n内容二。\n")
    assert rc == 0 and "W-STR-07" in _codes(rep)


def test_same_text_at_different_level_is_not_duplicate(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n## 小结\n\n内容。\n\n### 小结\n\n内容。\n")
    assert rc == 0 and "W-STR-07" not in _codes(rep)


def test_unclosed_code_fence_is_error(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n```python\nprint(1)\n")
    assert rc == 1 and "E-COD-01" in _codes(rep)


def test_closed_code_fence_is_not_flagged(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n```python\nprint(1)\n```\n")
    assert rc == 0 and "E-COD-01" not in _codes(rep)


@pytest.mark.parametrize("token", ["TODO", "TBD", "FIXME", "待补充", "{{name}}"])
def test_placeholder_residue_warns(tmp_path, monkeypatch, capsys, token):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n这里还有 %s 没写完。\n" % token)
    assert rc == 0 and "W-PH-01" in _codes(rep)


def test_placeholder_in_prose_examples_is_not_flagged(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n正常正文，行内代码 `TODO` 不算。\n\n"
                    "```md\n它只出现在代码块里 TODO 和 {{x}}\n```\n")
    assert rc == 0 and "W-PH-01" not in _codes(rep)


def test_xxx_placeholder_is_info(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n公司名称：XXX。\n")
    assert rc == 0 and "I-PH-02" in _codes(rep)


def test_normal_word_containing_xxx_is_not_flagged(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n尺码 XXXXL 与变量 abcXXXdef 都不是占位符。\n")
    assert rc == 0 and "I-PH-02" not in _codes(rep)


def test_raw_html_tag_is_info(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n<div>残留块</div>\n")
    assert rc == 0 and "I-HTML-01" in _codes(rep)


def test_whitelisted_html_and_code_block_html_are_not_flagged(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n换行<br>与<sub>2</sub>及<kbd>Ctrl</kbd>。\n\n"
                    "```html\n<div>示例</div>\n```\n")
    assert rc == 0 and "I-HTML-01" not in _codes(rep)


def test_strict_fails_on_warning(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys, "# 文档\n\n正文。  \n")
    assert rc == 0 and rep["summary"]["E"] == 0 and rep["summary"]["W"] >= 1
    rc2, _ = _lint(tmp_path, monkeypatch, capsys, "# 文档\n\n正文。  \n", "--strict")
    assert rc2 == 1


def test_strict_passes_clean_document(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys, "# 文档\n\n正文。\n", "--strict")
    assert rc == 0 and rep["summary"] == {"E": 0, "W": 0, "I": 0}


def test_json_findings_contain_required_fields(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys,
                    "# 文档\n\n[缺失](nope.md)\n")
    assert rc == 1 and rep["findings"]
    finding = rep["findings"][0]
    assert finding["rule_id"] == "E-LNK-01"
    assert finding["level"] == "E"
    assert isinstance(finding["line"], int) and finding["line"] >= 1
    assert isinstance(finding["message"], str) and finding["message"]
    assert finding["code"] == finding["rule_id"] and finding["msg"] == finding["message"]


def test_empty_file_is_handled_cleanly(tmp_path, monkeypatch, capsys):
    rc, rep = _lint(tmp_path, monkeypatch, capsys, "")
    assert rep["error"] is None
    assert isinstance(rep["findings"], list)
    assert "E-ENC-01" not in _codes(rep)


def test_pure_code_block_does_not_trigger_content_rules(tmp_path, monkeypatch, capsys):
    text = ("# 文档\n\n```\nTODO XXX {{x}} <div>\n"
            "[链接](nope.md)\n![图](nope.png)\n```\n")
    rc, rep = _lint(tmp_path, monkeypatch, capsys, text)
    assert rc == 0
    assert not ({"W-PH-01", "I-PH-02", "I-HTML-01", "E-LNK-01", "E-IMG-01", "E-COD-01"}
                & _codes(rep))


def test_invalid_utf8_is_handled_cleanly(tmp_path, monkeypatch, capsys):
    md = tmp_path / "bad.md"
    md.write_bytes(b"# \xff\xfe\n\nbody\n")
    ml = load_script("md_lint")
    monkeypatch.setattr(sys, "argv", ["md_lint", str(md), "--json"])
    rc = ml.main()
    rep = json.loads(capsys.readouterr().out)[0]
    assert rep["error"] is None and "E-ENC-01" in _codes(rep)
    assert rc == 1
