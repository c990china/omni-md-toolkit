# -*- coding: utf-8 -*-
"""统一配置文件 .omni.toml：解析、覆盖优先级、校验、3.10 回退、lint/convert 接入。"""
import json
import sys

import pytest

from conftest import load_script
from omni_md_toolkit import config


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_sections_and_types(tmp_path):
    cfg_file = _write(tmp_path / ".omni.toml", (
        "[defaults]\n"
        'out_dir = "out"\n'
        'lang = "en"\n'
        "jobs = 4\n"
        "verbose = true\n"
        "\n[paths]\n"
        'input = "docs"\n'
        'output = "dist"\n'
        "\n[lint]\n"
        'fail_on = "warning"\n'
    ))
    cfg = config.load_config(path=cfg_file, env={})
    assert cfg.effective["defaults"] == {
        "out_dir": "out", "lang": "en", "jobs": 4, "verbose": True}
    assert cfg.effective["paths"] == {"input": "docs", "output": "dist"}
    assert cfg.effective["lint"] == {"fail_on": "warning"}
    assert cfg.errors == [] and cfg.warnings == []


def test_empty_file_uses_defaults(tmp_path):
    cfg_file = _write(tmp_path / ".omni.toml", "")
    cfg = config.load_config(path=cfg_file, env={})
    assert cfg.effective["defaults"] == config.DEFAULTS["defaults"]
    assert cfg.effective["lint"] == config.DEFAULTS["lint"]


def test_precedence_file_overrides_defaults_and_env_overrides_file(tmp_path, monkeypatch):
    cfg_file = _write(tmp_path / ".omni.toml", (
        "[defaults]\n"
        'out_dir = "file_out"\n'
        "jobs = 2\n"
        "\n[lint]\n"
        'fail_on = "warning"\n'
    ))
    monkeypatch.setenv("OMNI_OUT_DIR", "env_out")
    monkeypatch.setenv("OMNI_JOBS", "8")
    monkeypatch.setenv("OMNI_LINT_FAIL_ON", "none")
    cfg = config.load_config(path=cfg_file)
    assert cfg.effective["defaults"]["out_dir"] == "env_out"
    assert cfg.effective["defaults"]["jobs"] == 8
    assert cfg.effective["lint"]["fail_on"] == "none"
    assert cfg.effective["defaults"]["lang"] == "zh"          # 未覆盖的仍为默认值
    assert cfg.to_dict()["precedence"] == ["defaults", "file", "env"]
    assert cfg.env_data["defaults"]["out_dir"] == "env_out"


def test_env_invalid_values_warn_and_are_ignored():
    cfg = config.load_config(path=None, env={
        "OMNI_JOBS": "abc", "OMNI_VERBOSE": "maybe", "OMNI_LINT_FAIL_ON": "bogus"},
        cwd=__import__("pathlib").Path(__file__).resolve().parent)
    assert cfg.effective["defaults"]["jobs"] == 1
    assert cfg.effective["defaults"]["verbose"] is False
    assert cfg.effective["lint"]["fail_on"] == "error"
    assert len(cfg.warnings) == 3


def test_validate_unknown_key_warns_and_strict_fails(tmp_path):
    config_md = load_script("config_md")
    _write(tmp_path / ".omni.toml", "[defaults]\nout_dir = \"x\"\nbogus_key = 1\n")
    assert config_md.main(["validate", "--config", str(tmp_path / ".omni.toml")]) == 0
    assert config_md.main(
        ["validate", "--strict", "--config", str(tmp_path / ".omni.toml")]) == 1


def test_validate_unknown_section_and_type_error(tmp_path, capsys):
    config_md = load_script("config_md")
    _write(tmp_path / ".omni.toml", "[nope]\na = 1\n[lint]\nfail_on = \"bad\"\n")
    rc = config_md.main(["validate", "--config", str(tmp_path / ".omni.toml")])
    assert rc == 1
    out = capsys.readouterr().out
    assert "未知节 [nope]" in out
    assert "lint.fail_on" in out


def test_syntax_error_reports_clearly(tmp_path, capsys):
    config_md = load_script("config_md")
    _write(tmp_path / ".omni.toml", "[defaults\nout_dir = \"x\"\n")
    rc = config_md.main(["validate", "--config", str(tmp_path / ".omni.toml")])
    assert rc == 1
    assert "TOML 语法错误" in capsys.readouterr().err


def test_missing_file_show_uses_defaults_and_validate_fails(tmp_path, monkeypatch, capsys):
    config_md = load_script("config_md")
    monkeypatch.chdir(tmp_path)
    rc = config_md.main(["show", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["config_file"] is None
    assert data["effective"]["defaults"] == config.DEFAULTS["defaults"]

    assert config_md.main(["validate"]) == 1
    assert config_md.main(["show", "--config", str(tmp_path / "nope.toml")]) == 1


def test_show_json_and_human_output(tmp_path, capsys):
    config_md = load_script("config_md")
    cfg_file = _write(tmp_path / ".omni.toml", "[defaults]\njobs = 3\n")
    assert config_md.main(["show", "--config", str(cfg_file), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["effective"]["defaults"]["jobs"] == 3
    assert data["file"]["defaults"]["jobs"] == 3

    assert config_md.main(["show", "--config", str(cfg_file)]) == 0
    out = capsys.readouterr().out
    assert "生效顺序" in out and "jobs = 3" in out


def test_python310_fallback_without_tomllib_or_tomli(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)
    assert config._toml_loads() is None

    cfg_file = _write(tmp_path / ".omni.toml", (
        "[defaults]\n"
        'out_dir = "out"\n'
        "jobs = 2\n"
        "verbose = true\n"
        "\n[lint]\n"
        'fail_on = "none"\n'
        "# 注释行\n"
    ))
    cfg = config.load_config(path=cfg_file, env={})
    assert cfg.effective["defaults"]["jobs"] == 2
    assert cfg.effective["defaults"]["verbose"] is True
    assert cfg.effective["lint"]["fail_on"] == "none"
    assert cfg.errors == []


def test_python310_fallback_unsupported_syntax_gives_hint(monkeypatch):
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)
    with pytest.raises(config.ConfigError) as exc:
        config.parse_toml("[defaults]\nitems = [1, 2]\n")
    assert "tomli" in str(exc.value) and "3.11" in str(exc.value)


def test_md_lint_reads_fail_on_from_config(tmp_path, monkeypatch):
    md_lint = load_script("md_lint")
    monkeypatch.chdir(tmp_path)
    md = _write(tmp_path / "a.md", "# 标题。\n\n正文。\n")   # 仅 W-STR-03 等警告，无 E
    monkeypatch.setattr(sys, "argv", ["md_lint", str(md), "--json"])
    assert md_lint.main() == 0                                # 默认 error：警告不拦截

    _write(tmp_path / ".omni.toml", "[lint]\nfail_on = \"warning\"\n")
    monkeypatch.setattr(sys, "argv", ["md_lint", str(md), "--json"])
    assert md_lint.main() == 2                                # 配置 warning：警告→退出码 2

    monkeypatch.setattr(sys, "argv", ["md_lint", str(md), "--json", "--fail-on", "none"])
    assert md_lint.main() == 0                                # 命令行显式参数优先


def test_convert_reads_out_dir_from_config(tmp_path, monkeypatch):
    convert = load_script("convert")
    monkeypatch.chdir(tmp_path)
    src = _write(tmp_path / "note.txt", "Hello world.\n\nSecond paragraph.\n")

    rc = convert.run(str(src), out=None, do_gate=False)
    assert rc == 0
    assert (tmp_path / "note.md").is_file()

    src2 = _write(tmp_path / "note2.txt", "Another note.\n")
    _write(tmp_path / ".omni.toml", "[defaults]\nout_dir = \"out\"\n")
    rc = convert.run(str(src2), out=None, do_gate=False)
    assert rc == 0
    assert (tmp_path / "out" / "note2.md").is_file()

    explicit = tmp_path / "custom.md"
    rc = convert.run(str(src2), out=str(explicit), do_gate=False)
    assert rc == 0 and explicit.is_file()


def test_invalid_config_file_values_do_not_take_effect(tmp_path, monkeypatch, capsys):
    _write(tmp_path / ".omni.toml", "[defaults]\nout_dir = \"bad_out\"\njobs = 0\n[lint]\nfail_on = \"warning\"\n")
    cfg = config.load_config(path=tmp_path / ".omni.toml", env={})
    assert cfg.errors
    assert cfg.effective["defaults"]["out_dir"] == ""
    assert cfg.effective["lint"]["fail_on"] == "error"
    monkeypatch.chdir(tmp_path)
    convert = load_script("convert")
    src = _write(tmp_path / "note3.txt", "Hello config guard.\n")
    assert convert.run(str(src), out=None, do_gate=False) == 0
    assert (tmp_path / "note3.md").is_file() and not (tmp_path / "bad_out").exists()
    assert "配置存在错误" in capsys.readouterr().err
    md_lint = load_script("md_lint")
    md = _write(tmp_path / "b.md", "# 标题。\n\n正文。\n")
    monkeypatch.setattr(sys, "argv", ["md_lint", str(md), "--json"])
    assert md_lint.main() == 0
    assert "配置存在错误" in capsys.readouterr().err
