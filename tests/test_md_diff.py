# -*- coding: utf-8 -*-
"""md_diff：Markdown 结构差异比较（标题 / 文本 / 代码块 / 表格 / 链接）。"""
import json

from conftest import load_script


def write_md(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def run_diff(tmp_path, old_text, new_text, extra=None):
    mod = load_script("md_diff")
    old = write_md(tmp_path / "old.md", old_text)
    new = write_md(tmp_path / "new.md", new_text)
    args = [str(old), str(new)] + (extra or [])
    rc = mod.main(args)
    return rc, mod, old, new


def test_no_differences(tmp_path, capsys):
    text = "# 标题\n\n一段正文。\n\n```python\nprint(1)\n```\n\n| a | b |\n| - | - |\n| 1 | 2 |\n\n[链接](https://example.com)\n"
    rc, _, _, _ = run_diff(tmp_path, text, text, ["--exit-code"])
    assert rc == 0
    assert "无结构差异" in capsys.readouterr().out


def test_heading_added_removed_moved(tmp_path, capsys):
    old = "# 根\n\n## A\n\n## B\n\n## C\n"
    new = "# 根\n\n## C\n\n## B\n\n## D\n"
    rc, mod, old_p, new_p = run_diff(tmp_path, old, new, ["--json"])
    assert rc == 0
    diff = json.loads(capsys.readouterr().out)
    assert diff["headings"]["added"] == [{"level": 2, "text": "D"}]
    assert diff["headings"]["removed"] == [{"level": 2, "text": "A"}]
    moved = [h["text"] for h in diff["headings"]["moved"]]
    assert moved == ["C"]
    assert diff["headings"]["added"]
    assert mod is not None and old_p.exists() and new_p.exists()


def test_paragraph_and_list_changes(tmp_path, capsys):
    old = "段落一\n\n段落二\n\n- 项 A\n- 项 B\n"
    new = "段落一\n\n段落二改\n\n- 项 A\n- 项 C\n"
    diff = None
    mod = load_script("md_diff")
    returncode = mod.main([str(write_md(tmp_path / "old.md", old)),
                           str(write_md(tmp_path / "new.md", new)), "--json"])
    assert returncode == 0
    diff = json.loads(capsys.readouterr().out)
    assert diff["text"]["paragraphs"]["modified"] == 1
    assert diff["text"]["lists"]["modified"] == 1


def test_code_block_added_removed_modified(tmp_path, capsys):
    old = "```python\nprint(1)\n```\n\n```js\nlet a = 1;\n```\n\n```bash\necho hi\n```\n"
    new = "```python\nprint(2)\n```\n\n```js\nlet a = 1;\n```\n\n```go\nfmt.Println(1)\n```\n"
    mod = load_script("md_diff")
    assert mod.main([str(write_md(tmp_path / "old.md", old)),
                     str(write_md(tmp_path / "new.md", new)), "--json"]) == 0
    diff = json.loads(capsys.readouterr().out)
    assert len(diff["code"]["added"]) == 1 and diff["code"]["added"][0]["language"] == "go"
    assert len(diff["code"]["removed"]) == 1 and diff["code"]["removed"][0]["language"] == "bash"
    assert len(diff["code"]["modified"]) == 1
    assert diff["code"]["modified"][0]["language"] == "python"
    assert diff["code"]["modified"][0]["from_hash"] != diff["code"]["modified"][0]["to_hash"]


def test_table_column_and_row_changes(tmp_path, capsys):
    old = "| 名称 | 数量 |\n| --- | --- |\n| a | 1 |\n| b | 2 |\n"
    new = "| 名称 | 数量 | 备注 |\n| --- | --- | --- |\n| a | 1 | ok |\n"
    mod = load_script("md_diff")
    assert mod.main([str(write_md(tmp_path / "old.md", old)),
                     str(write_md(tmp_path / "new.md", new)), "--json"]) == 0
    diff = json.loads(capsys.readouterr().out)
    assert len(diff["tables"]["modified"]) == 1
    mod_entry = diff["tables"]["modified"][0]
    assert mod_entry["columns"]["added"] == ["备注"]
    assert mod_entry["columns"]["removed"] == []
    assert mod_entry["rows"] == {"from": 2, "to": 1, "delta": -1}


def test_links_added_removed(tmp_path, capsys):
    old = "见 [A](https://a.example) 和 ![图](https://img.example/x.png)\n"
    new = "见 [B](https://b.example) 和 ![图](https://img.example/x.png)\n"
    mod = load_script("md_diff")
    assert mod.main([str(write_md(tmp_path / "old.md", old)),
                     str(write_md(tmp_path / "new.md", new)), "--json"]) == 0
    diff = json.loads(capsys.readouterr().out)
    assert diff["links"]["added"] == ["https://b.example"]
    assert diff["links"]["removed"] == ["https://a.example"]


def test_json_shape(tmp_path, capsys):
    old = "# A\n\n正文\n"
    new = "# A\n\n## B\n\n正文改\n"
    mod = load_script("md_diff")
    assert mod.main([str(write_md(tmp_path / "old.md", old)),
                     str(write_md(tmp_path / "new.md", new)), "--json"]) == 0
    diff = json.loads(capsys.readouterr().out)
    for key in ("headings", "text", "code", "tables", "links"):
        assert key in diff
    assert set(diff["headings"]) == {"added", "removed", "moved"}
    assert set(diff["code"]) == {"added", "removed", "modified"}
    assert set(diff["tables"]) == {"added", "removed", "modified"}
    assert set(diff["links"]) == {"added", "removed"}


def test_exit_code_flag(tmp_path):
    mod = load_script("md_diff")
    old = write_md(tmp_path / "old.md", "# A\n")
    new = write_md(tmp_path / "new.md", "# B\n")
    assert mod.main([str(old), str(new)]) == 0
    assert mod.main([str(old), str(new), "--exit-code"]) == 1
    assert mod.main([str(old), str(old), "--exit-code"]) == 0


def test_summary_only_stats_line(tmp_path, capsys):
    mod = load_script("md_diff")
    old = write_md(tmp_path / "old.md", "# A\n")
    new = write_md(tmp_path / "new.md", "# A\n\n## B\n")
    assert mod.main([str(old), str(new), "--summary"]) == 0
    out = capsys.readouterr().out.strip()
    assert "\n" not in out
    assert "标题 +1 -0 ~0" in out


def test_ignore_whitespace(tmp_path, capsys):
    old = "# 标 题\n\n段落  文本\n\n```python\nx = 1\n```\n"
    new = "# 标 题\n\n段落 文本\n\n```python\nx  =  1\n```\n"
    mod = load_script("md_diff")
    old_p = write_md(tmp_path / "old.md", old)
    new_p = write_md(tmp_path / "new.md", new)
    assert mod.main([str(old_p), str(new_p), "--ignore-whitespace", "--exit-code"]) == 0
    assert "无结构差异" in capsys.readouterr().out
    assert mod.main([str(old_p), str(new_p), "--exit-code"]) == 1


def test_empty_files(tmp_path, capsys):
    mod = load_script("md_diff")
    empty = write_md(tmp_path / "empty.md", "")
    content = write_md(tmp_path / "content.md", "# 标题\n\n正文\n")
    assert mod.main([str(empty), str(empty), "--exit-code"]) == 0
    assert "无结构差异" in capsys.readouterr().out
    assert mod.main([str(empty), str(content), "--exit-code"]) == 1
    out = capsys.readouterr().out
    assert "新增 1" in out and "删除 0" in out


def test_missing_file(tmp_path, capsys):
    mod = load_script("md_diff")
    existing = write_md(tmp_path / "a.md", "# A\n")
    missing = tmp_path / "missing.md"
    assert mod.main([str(existing), str(missing)]) == 1
    err = capsys.readouterr().err
    assert "找不到输入文件" in err
    assert mod.main([str(missing), str(existing)]) == 1
    assert "找不到输入文件" in capsys.readouterr().err


def test_heading_inside_fence_not_counted(tmp_path, capsys):
    old = "# 真标题\n\n```md\n# 假标题\n```\n"
    new = "# 真标题\n\n```md\n# 假标题\n## 另一个假标题\n```\n"
    mod = load_script("md_diff")
    assert mod.main([str(write_md(tmp_path / "old.md", old)),
                     str(write_md(tmp_path / "new.md", new)), "--json"]) == 0
    diff = json.loads(capsys.readouterr().out)
    assert diff["headings"] == {"added": [], "removed": [], "moved": []}
    assert len(diff["code"]["modified"]) == 1


def test_no_headings_document(tmp_path, capsys):
    old = "只有正文。\n\n[链接](https://a.example)\n"
    new = "只有正文。\n"
    mod = load_script("md_diff")
    assert mod.main([str(write_md(tmp_path / "old.md", old)),
                     str(write_md(tmp_path / "new.md", new)), "--json"]) == 0
    diff = json.loads(capsys.readouterr().out)
    assert diff["headings"] == {"added": [], "removed": [], "moved": []}
    assert diff["links"]["removed"] == ["https://a.example"]


def test_streaming_large_input(tmp_path, capsys):
    mod = load_script("md_diff")
    def make_lines():
        for i in range(20000):
            yield "段落 %d\n" % i
            yield "\n"

    old_lines = make_lines()
    new_lines = make_lines()
    old_struct = mod.parse_lines(old_lines)
    new_struct = mod.parse_lines(new_lines)
    assert len(old_struct["paragraphs"]) == 20000
    assert not mod.has_changes(mod.diff_structures(old_struct, new_struct))
