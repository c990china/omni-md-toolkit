"""llm_review 作业单配置：规则清单、本地模板、preset、JSON 输出与 dry-run。"""
import json

from conftest import load_script

LONG_A = "第一段很长的原文内容用于检查是否缺失，这是一段超过十二个字符的正文。"
LONG_B = "第二段也很长的原文内容用于检查是否缺失，这也是一段超过十二个字符的正文。"


def _write_pair(tmp_path, md_body=None, src_body=None):
    src = tmp_path / "source.txt"
    md = tmp_path / "source.md"
    if src_body is None:
        src_body = "# 标题\n\n%s\n\n%s\n" % (LONG_A, LONG_B)
    if md_body is None:
        md_body = "# 标题\n\n%s\n" % LONG_A
    src.write_text(src_body, encoding="utf-8")
    md.write_text(md_body, encoding="utf-8")
    return src, md


def _run(monkeypatch, capsys, *argv):
    mod = load_script("llm_review")
    monkeypatch.setattr("sys.argv", ["llm_review", *argv])
    rc = mod.main()
    captured = capsys.readouterr()
    return rc, captured


def test_default_text_worksheet_keeps_legacy_layout(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md))

    assert rc == 2
    assert captured.out == ""
    assert "① 疑似缺失的原文内容：1 处" in captured.err
    assert LONG_B in captured.err
    assert "② 表格问题" in captured.err
    assert "③ 标题骨架问题" in captured.err
    assert "④ 图片" in captured.err
    assert "[核对] 共 1 处待核对" in captured.err


def test_out_list_writes_rendered_text(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    out = tmp_path / "list.txt"
    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--out-list", str(out))

    assert rc == 2
    assert out.is_file()
    assert "① 疑似缺失的原文内容：1 处" in out.read_text(encoding="utf-8")
    assert "作业单已写入" in captured.err


def test_json_format_structure_and_exit_code(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md), "--format", "json")

    assert rc == 2
    payload = json.loads(captured.out)
    assert payload["source"] == str(src)
    assert payload["md"] == str(md)
    assert payload["summary"] == {
        "missing": 1, "tables": 0, "headings": 0, "images": 0, "total": 1,
    }
    assert len(payload["issues"]) == 1
    issue = payload["issues"][0]
    assert set(issue) == {"rule", "severity", "line", "message", "suggestion"}
    assert issue["rule"] == "missing"
    assert issue["severity"] == "error"
    assert issue["line"] == 0
    assert LONG_B in issue["message"]
    assert issue["suggestion"]


def test_json_format_clean_exit_zero(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path, md_body="# 标题\n\n%s\n\n%s\n" % (LONG_A, LONG_B))
    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md), "--format", "json")

    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["issues"] == []
    assert payload["summary"]["total"] == 0


def test_rules_file_runs_only_selected_checks(tmp_path, monkeypatch, capsys):
    md_body = "# 标题\n\n%s\n\n| a | b |\n| 1 | 2 |\n" % LONG_A
    src, md = _write_pair(tmp_path, md_body=md_body)
    rules = tmp_path / "rules.txt"
    rules.write_text("# 只看表格\n\n tables \n\n", encoding="utf-8")

    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--rules-file", str(rules), "--format", "json")
    assert rc == 2
    payload = json.loads(captured.out)
    assert payload["issues"]
    assert {it["rule"] for it in payload["issues"]} == {"tables"}
    assert payload["summary"]["missing"] == 0
    assert payload["summary"]["tables"] == len(payload["issues"])

    rules.write_text("missing\n", encoding="utf-8")
    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--rules-file", str(rules), "--format", "json")
    assert rc == 2
    payload = json.loads(captured.out)
    assert {it["rule"] for it in payload["issues"]} == {"missing"}
    assert payload["summary"]["tables"] == 0


def test_rules_file_unknown_rule_exits_one(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    rules = tmp_path / "rules.txt"
    rules.write_text("missing\nbogus_rule\n", encoding="utf-8")

    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--rules-file", str(rules))

    assert rc == 1
    assert captured.out == ""
    assert "未知规则 id" in captured.err and "bogus_rule" in captured.err
    assert "Traceback" not in captured.err


def test_template_file_replaces_placeholders(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    tpl = tmp_path / "tpl.txt"
    tpl.write_text("SRC={source}\nMD={md}\nTOTAL={total}\n{issues}\n", encoding="utf-8")

    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--template-file", str(tpl))

    assert rc == 2
    assert "SRC=%s" % src in captured.err
    assert "MD=%s" % md in captured.err
    assert "TOTAL=1" in captured.err
    assert "[missing | error | 全文]" in captured.err


def test_template_file_missing_placeholders_are_tolerated(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    tpl = tmp_path / "tpl.txt"
    tpl.write_text("只显示总数：{total}\n", encoding="utf-8")

    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--template-file", str(tpl))

    assert rc == 2
    assert "只显示总数：1" in captured.err
    assert "{source}" not in captured.err


def test_template_file_output_used_by_out_list(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    tpl = tmp_path / "tpl.txt"
    tpl.write_text("T={total} {issues}", encoding="utf-8")
    out = tmp_path / "list.txt"

    rc, _ = _run(monkeypatch, capsys, str(src), "--md", str(md),
                 "--template-file", str(tpl), "--out-list", str(out))

    assert rc == 2
    content = out.read_text(encoding="utf-8")
    assert content.startswith("T=1 ")
    assert "[missing |" in content


def test_missing_template_file_exits_one(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--template-file", str(tmp_path / "no_such_tpl.txt"))

    assert rc == 1
    assert "无法读取模板文件" in captured.err
    assert "Traceback" not in captured.err


def test_presets_render_different_text_but_same_json(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    texts = {}
    for preset in ("default", "strict", "rag"):
        rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                            "--preset", preset)
        assert rc == 2
        texts[preset] = captured.err
    assert len(set(texts.values())) == 3
    assert "严格" in texts["strict"]
    assert "RAG" in texts["rag"] and "分块" in texts["rag"]

    payloads = []
    for preset in ("default", "strict", "rag"):
        rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                            "--preset", preset, "--format", "json")
        assert rc == 2
        payloads.append(json.loads(captured.out))
    assert payloads[0] == payloads[1] == payloads[2]


def test_unknown_preset_exits_one(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--preset", "nope")

    assert rc == 1
    assert "未知 preset" in captured.err


def test_dry_run_does_not_write_out_list_or_touch_files(tmp_path, monkeypatch, capsys):
    src, md = _write_pair(tmp_path)
    out = tmp_path / "list.txt"
    out.write_text("KEEP\n", encoding="utf-8")
    fresh = tmp_path / "never.txt"
    src_before = src.read_text(encoding="utf-8")
    md_before = md.read_text(encoding="utf-8")

    rc, captured = _run(monkeypatch, capsys, str(src), "--md", str(md),
                        "--out-list", str(out), "--dry-run")

    assert rc == 2
    assert out.read_text(encoding="utf-8") == "KEEP\n"
    assert not fresh.exists()
    assert "① 疑似缺失的原文内容：1 处" in captured.err
    assert "--dry-run" in captured.err
    assert src.read_text(encoding="utf-8") == src_before
    assert md.read_text(encoding="utf-8") == md_before


def test_exit_codes_zero_two_one(tmp_path, monkeypatch, capsys):
    clean_src, clean_md = _write_pair(
        tmp_path,
        md_body="# 标题\n\n%s\n\n%s\n" % (LONG_A, LONG_B),
    )
    rc, captured = _run(monkeypatch, capsys, str(clean_src), "--md", str(clean_md))
    assert rc == 0
    assert "未发现待核对项" in captured.err

    bad_src, bad_md = _write_pair(tmp_path)
    rc, _ = _run(monkeypatch, capsys, str(bad_src), "--md", str(bad_md))
    assert rc == 2

    rc, captured = _run(monkeypatch, capsys, str(tmp_path / "missing.txt"))
    assert rc == 1
    assert "源文件不存在" in captured.err
