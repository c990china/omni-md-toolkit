"""doctor：环境自检的返回码、表格输出与 --json 结构；completion 输出生成。"""
import json

from conftest import load_script


def test_doctor_runs_and_prints_table(capsys):
    mod = load_script("doctor")
    rc = mod.main([])
    out, err = capsys.readouterr()
    assert rc == 0
    assert "STATUS" in out and "汇总" in out
    assert "python_version" in out and "cwd_writable" in out
    assert err == ""


def test_doctor_json_structure(capsys):
    mod = load_script("doctor")
    rc = mod.main(["--json"])
    out, err = capsys.readouterr()
    payload = json.loads(out)
    assert set(payload) >= {"ok", "python", "platform", "cwd", "summary", "checks"}
    assert set(payload["summary"]) >= {"pass", "warn", "fail"}
    assert payload["summary"]["pass"] + payload["summary"]["warn"] + payload["summary"]["fail"] == len(payload["checks"])
    assert payload["ok"] == (payload["summary"]["fail"] == 0)
    assert rc == (0 if payload["ok"] else 1)
    names = {c["name"] for c in payload["checks"]}
    assert {"python_version", "markitdown_version", "word_com", "cwd_writable"} <= names
    assert {"dep_markitdown", "dep_docx", "dep_pptx", "dep_fitz", "dep_pandas",
            "dep_openpyxl", "dep_bs4", "dep_lxml", "dep_mobi"} <= names
    for c in payload["checks"]:
        assert c["status"] in {"PASS", "WARN", "FAIL"}
        assert "detail" in c and "fix" in c
    assert err == ""


def test_check_python_version_boundaries():
    mod = load_script("doctor")
    assert mod.check_python_version((3, 9, 18))["status"] == "FAIL"
    assert mod.check_python_version((3, 10, 0))["status"] == "PASS"
    assert mod.check_python_version((3, 14, 9))["status"] == "PASS"
    assert mod.check_python_version((3, 15, 0))["status"] == "FAIL"


def test_completion_outputs_commands(capsys):
    mod = load_script("completion")
    for shell in ("bash", "zsh", "powershell"):
        rc = mod.main([shell])
        out, err = capsys.readouterr()
        assert rc == 0
        assert out.strip()
        assert "convert" in out and "pipeline" in out
        assert "doctor" in out and "completion" in out
        assert err == ""


def test_doctor_and_completion_are_cli_commands():
    from omni_md_toolkit import cli

    assert "doctor" in cli.COMMANDS and "completion" in cli.COMMANDS

