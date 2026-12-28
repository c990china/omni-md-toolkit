# -*- coding: utf-8 -*-
"""cmd_ref 子命令：从 cli.COMMANDS 与各脚本 --help 导出命令参考文档。"""
import json
import re
import shutil
import subprocess
import sys

import pytest
from conftest import load_script

from omni_md_toolkit import __version__, cli


def make_fake_cli(commands, aliases=None, scripts_dir=None, version="9.9.9"):
    class FakeCli:
        pass

    mod = FakeCli()
    mod.COMMANDS = dict(commands)
    mod._SCRIPT_ALIASES = dict(aliases or {})
    mod.__version__ = version

    def script_name(name):
        return mod._SCRIPT_ALIASES.get(name, name)

    mod.script_name = script_name
    if scripts_dir is not None:
        mod.scripts_dir = lambda: scripts_dir
    return mod


def write_script(directory, name, body):
    path = directory / f"{name}.py"
    path.write_text(body, encoding="utf-8")
    return path


ARG_HELP_SCRIPT = (
    "import argparse\n"
    "ap = argparse.ArgumentParser(prog='{prog}', description='demo')\n"
    "ap.add_argument('--alpha', action='store_true', help='alpha flag')\n"
    "ap.add_argument('-n', '--num', type=int, help='number')\n"
    "ap.parse_args()\n"
)

SPECIAL_HELP = (
    "usage: weird.py [-h]\n"
    "\n"
    "options:\n"
    "  -h, --help  show help\n"
    "\n"
    ".leading dot line\n"
    "'leading quote line\n"
    "a-b \\ back\n"
)


@pytest.fixture
def cmd_ref_mod():
    return load_script("cmd_ref")


def run_with_fake(mod, monkeypatch, fake_cli, argv, capsys):
    monkeypatch.setattr(mod, "load_cli_module", lambda: fake_cli)
    rc = mod.main(argv)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


# ---------------------------------------------------------------- 输出格式

def test_markdown_with_real_commands_lists_all_in_order(cmd_ref_mod, capsys, monkeypatch):
    monkeypatch.setattr(cmd_ref_mod, "load_cli_module", lambda: cli)
    rc = cmd_ref_mod.main(["--offline"])
    captured = capsys.readouterr()
    assert rc == 0
    out = captured.out
    assert "# omni-md-toolkit 命令参考" in out
    assert "## 命令总览" in out
    assert "| 子命令 | 脚本 | 一句话说明 |" in out
    assert "```text" in out
    headings = re.findall(r"^## (.+)$", out, re.M)
    assert headings[0] == "命令总览"
    assert headings[1:] == list(cli.COMMANDS)
    for name in cli.COMMANDS:
        assert name in out
        assert f"| {name} | {cli.script_name(name)} |" in out


def test_json_real_commands_fields_and_alias_annotations(cmd_ref_mod, capsys, monkeypatch):
    monkeypatch.setattr(cmd_ref_mod, "load_cli_module", lambda: cli)
    rc = cmd_ref_mod.main(["--offline", "--format", "json"])
    captured = capsys.readouterr()
    assert rc == 0
    lines = captured.out.splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["version"] == __version__
    assert [entry["name"] for entry in data["commands"]] == list(cli.COMMANDS)
    for entry in data["commands"]:
        assert set(entry) == {"name", "script", "description", "usage", "options", "help_text"}
        assert entry["script"] == cli.script_name(entry["name"])
        assert entry["description"] == cli.COMMANDS[entry["name"]]
        assert entry["usage"] == "" and entry["options"] == [] and entry["help_text"] == ""

    rc = cmd_ref_mod.main(
        ["--offline", "--format", "json", "--commands", "toc,split,merge", "--include-aliases"])
    captured = capsys.readouterr()
    assert rc == 0
    data = json.loads(captured.out)
    by_name = {entry["name"]: entry for entry in data["commands"]}
    assert [entry["name"] for entry in data["commands"]] == ["toc", "split", "merge"]
    assert "toc→toc_md" in by_name["toc"]["description"]
    assert "split→split_md" in by_name["split"]["description"]
    assert "merge→merge_md" in by_name["merge"]["description"]
    assert by_name["toc"]["script"] == "toc_md"


def test_man_escapes_roff_specials_and_has_required_sections(cmd_ref_mod, tmp_path, capsys, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    write_script(
        scripts, "weird",
        "import sys\nif '--help' in sys.argv:\n    sys.stdout.write(%r)\n    sys.exit(0)\n"
        "raise SystemExit(1)\n" % SPECIAL_HELP)
    desc = '中文 `反引号` | 管道 & <tag> "引号" - 横线'
    fake = make_fake_cli({"weird": desc}, scripts_dir=scripts)
    rc, out, err = run_with_fake(cmd_ref_mod, monkeypatch, fake, ["--format", "man"], capsys)
    assert rc == 0 and err == ""
    assert ".TH omni-md-toolkit 1" in out
    assert ".SH COMMANDS" in out
    assert ".TP" in out
    assert "\\fBweird\\fP" in out
    assert "\\-h" in out
    assert "\\.leading dot line" in out
    assert "\\'leading quote line" in out
    assert "a\\-b \\\\ back" in out
    assert "\\- 横线" in out

    for line in out.splitlines():
        if line.startswith(cmd_ref_mod.ROFF_DIRECTIVES):
            continue
        assert not line.startswith(".")
        assert not line.startswith("'")

    escaped = cmd_ref_mod.roff_escape(".dot\n'quote\nx-y \\ z")
    assert escaped.splitlines() == ["\\.dot", "\\'quote", "x\\-y \\\\ z"]

    if shutil.which("groff"):
        proc = subprocess.run(["groff", "-man", "-Tutf8"], input=out.encode("utf-8"),
                              capture_output=True, check=False)
        assert proc.returncode == 0
        assert "weird" in proc.stdout.decode("utf-8", "replace")


def test_help_parsing_and_failure_timeout_utf8_degrade(cmd_ref_mod, tmp_path, capsys, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    write_script(scripts, "alpha", ARG_HELP_SCRIPT.format(prog="alpha.py"))
    write_script(scripts, "broken", "import sys\nsys.exit(3)\n")
    write_script(scripts, "slow", "import time\ntime.sleep(5)\n")
    write_script(
        scripts, "badutf8",
        "import sys\nsys.stdout.buffer.write(b'\\xff\\xfe')\n")
    fake = make_fake_cli(
        {"alpha": "alpha 说明", "broken": "坏脚本", "slow": "慢脚本", "badutf8": "非 UTF8"},
        scripts_dir=scripts)

    rc, out, err = run_with_fake(cmd_ref_mod, monkeypatch, fake,
                                 ["--format", "json", "--commands", "alpha"], capsys)
    assert rc == 0 and err == ""
    assert len(out.splitlines()) == 1
    entry = json.loads(out)["commands"][0]
    assert entry["script"] == "alpha"
    assert "alpha.py" in entry["usage"] and entry["usage"].startswith("alpha.py")
    assert "-h, --help" in entry["options"]
    assert "--alpha" in entry["options"]
    assert any("--num" in opt for opt in entry["options"])
    assert "usage: alpha.py" in entry["help_text"]
    assert "\r" not in entry["help_text"]
    assert all(line == line.rstrip() for line in entry["help_text"].splitlines())

    rc, out, err = run_with_fake(
        cmd_ref_mod, monkeypatch, fake,
        ["--format", "md", "--commands", "alpha,broken,slow,badutf8", "--help-timeout", "0.3"],
        capsys)
    assert rc == 0
    assert "## alpha" in out and "## broken" in out and "## slow" in out and "## badutf8" in out
    assert "usage: alpha.py" in out
    assert "[警告] broken" in err and "非零退出码 3" in err
    assert "[警告] slow" in err and "超时" in err
    assert "[警告] badutf8" in err and "UTF-8" in err


# ---------------------------------------------------------------- 命令选择 / 离线 / 脚本缺失

def test_commands_subset_order_dedupe_and_validation(cmd_ref_mod, tmp_path, capsys, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("a", "b", "c", "d"):
        write_script(scripts, name, "print('ok')\n")
    fake = make_fake_cli({"a": "A", "b": "B", "c": "C", "d": "D"}, scripts_dir=scripts)

    rc, out, err = run_with_fake(
        cmd_ref_mod, monkeypatch, fake,
        ["--offline", "--format", "json", "--commands", "c,a,c"], capsys)
    assert rc == 0 and err == ""
    assert [entry["name"] for entry in json.loads(out)["commands"]] == ["c", "a"]

    rc, out, err = run_with_fake(
        cmd_ref_mod, monkeypatch, fake, ["--offline", "--commands", "nope"], capsys)
    assert rc != 0 and out == "" and "未知子命令：nope" in err and "Traceback" not in err

    rc, out, err = run_with_fake(
        cmd_ref_mod, monkeypatch, fake, ["--offline", "--commands", "a,,b"], capsys)
    assert rc != 0 and out == "" and "空项" in err and "Traceback" not in err


def test_offline_never_calls_subprocess(cmd_ref_mod, tmp_path, capsys, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    write_script(scripts, "alpha", ARG_HELP_SCRIPT.format(prog="alpha.py"))
    fake = make_fake_cli({"alpha": "alpha 说明"}, scripts_dir=scripts)

    def forbidden(*args, **kwargs):
        raise AssertionError("--offline 不应启动子进程")

    monkeypatch.setattr(cmd_ref_mod.subprocess, "run", forbidden)
    monkeypatch.setattr(cmd_ref_mod, "load_cli_module", lambda: fake)
    rc = cmd_ref_mod.main(["--offline", "--format", "json", "--commands", "alpha"])
    captured = capsys.readouterr()
    assert rc == 0
    entry = json.loads(captured.out)["commands"][0]
    assert entry["description"] == "alpha 说明"
    assert entry["usage"] == "" and entry["options"] == [] and entry["help_text"] == ""


def test_missing_script_and_missing_cli_module_exit_1_without_traceback(
        cmd_ref_mod, tmp_path, capsys, monkeypatch):
    original_loader = cmd_ref_mod.load_cli_module
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    fake = make_fake_cli({"ghost": "不存在的脚本"}, scripts_dir=scripts)
    out_file = tmp_path / "ghost.md"
    rc, out, err = run_with_fake(
        cmd_ref_mod, monkeypatch, fake,
        ["--offline", "-o", str(out_file)], capsys)
    assert rc == 1
    assert "脚本不存在" in err and "ghost" in err and "Traceback" not in err
    assert not out_file.exists()

    monkeypatch.setattr(cmd_ref_mod, "load_cli_module", original_loader)
    monkeypatch.setattr(cmd_ref_mod.importlib, "import_module",
                        lambda *a, **k: (_ for _ in ()).throw(ImportError("no package")))
    monkeypatch.setattr(cmd_ref_mod, "__file__",
                        str(tmp_path / "repo" / "scripts" / "cmd_ref.py"))
    rc = cmd_ref_mod.main(["--offline"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "找不到 omni_md_toolkit 命令行模块" in captured.err
    assert "Traceback" not in captured.err


# ---------------------------------------------------------------- 写文件 / 确定性 / --check

def test_output_file_utf8_lf_reproducible_and_check_drift(cmd_ref_mod, tmp_path, capsys, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("a", "b"):
        write_script(scripts, name, ARG_HELP_SCRIPT.format(prog=name + ".py"))
    fake = make_fake_cli({"a": "A | 说明 & <tag> `code`", "b": "B 说明"}, scripts_dir=scripts)
    monkeypatch.setattr(cmd_ref_mod, "load_cli_module", lambda: fake)

    rc = cmd_ref_mod.main(["--offline"])
    first = capsys.readouterr().out
    assert rc == 0
    out_path = tmp_path / "nested" / "cmd_ref.md"
    rc = cmd_ref_mod.main(["--offline", "-o", str(out_path)])
    captured = capsys.readouterr()
    assert rc == 0 and captured.out == "" and captured.err == ""
    raw = out_path.read_bytes()
    assert raw == first.encode("utf-8")
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in raw
    assert raw.endswith(b"\n")

    rc = cmd_ref_mod.main(["--offline", "-o", str(out_path)])
    assert rc == 0
    assert out_path.read_bytes() == raw

    rc = cmd_ref_mod.main(["--offline", "--check", str(out_path)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "命令参考已是最新" in captured.out

    drifted = raw + b"\nextra line\n"
    out_path.write_bytes(drifted)
    rc = cmd_ref_mod.main(["--offline", "--check", str(out_path)])
    captured = capsys.readouterr()
    assert rc == 1
    assert "行差异" in captured.out
    assert "请重新运行 cmd_ref -o" in captured.out
    assert out_path.read_bytes() == drifted

    json_path = tmp_path / "ref.json"
    rc = cmd_ref_mod.main(["--offline", "--format", "json", "-o", str(json_path)])
    assert rc == 0
    rc = cmd_ref_mod.main(["--offline", "--format", "json", "--check", str(json_path)])
    captured = capsys.readouterr()
    assert rc == 0 and "命令参考已是最新" in captured.out
    rc = cmd_ref_mod.main(["--offline", "--format", "md", "--check", str(json_path)])
    captured = capsys.readouterr()
    assert rc == 1 and "行差异" in captured.out


# ---------------------------------------------------------------- 干净报错

def test_clean_errors_and_no_partial_files(cmd_ref_mod, tmp_path, capsys, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    write_script(scripts, "alpha", ARG_HELP_SCRIPT.format(prog="alpha.py"))
    fake = make_fake_cli({"alpha": "alpha 说明"}, scripts_dir=scripts)
    monkeypatch.setattr(cmd_ref_mod, "load_cli_module", lambda: fake)

    out_file = tmp_path / "bad_format.md"
    rc = cmd_ref_mod.main(["--offline", "--format", "xml", "-o", str(out_file)])
    captured = capsys.readouterr()
    assert rc != 0 and "非法 --format" in captured.err and "Traceback" not in captured.err
    assert not out_file.exists()

    rc = cmd_ref_mod.main(["--offline", "--help-timeout", "0"])
    captured = capsys.readouterr()
    assert rc != 0 and "必须是正数" in captured.err and "Traceback" not in captured.err

    rc = cmd_ref_mod.main(["--offline", "-o", str(tmp_path)])
    captured = capsys.readouterr()
    assert rc != 0 and "输出路径是目录" in captured.err and "Traceback" not in captured.err

    missing = tmp_path / "missing.md"
    rc = cmd_ref_mod.main(["--offline", "--check", str(missing)])
    captured = capsys.readouterr()
    assert rc != 0 and "文件不存在" in captured.err and "Traceback" not in captured.err
    assert not missing.exists()

    combo = tmp_path / "combo.md"
    rc = cmd_ref_mod.main(["--offline", "--check", str(out_file), "-o", str(combo)])
    captured = capsys.readouterr()
    assert rc != 0 and "不能同时使用" in captured.err and "Traceback" not in captured.err
    assert not combo.exists()


def test_fallback_loads_cli_from_repo_layout(cmd_ref_mod, tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    pkg = repo / "src" / "omni_md_toolkit"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('__version__ = "3.2.1"\n', encoding="utf-8")
    (pkg / "cli.py").write_text(
        "from . import __version__\n"
        "COMMANDS = {'alpha': '千问', 'beta': '二问'}\n"
        "_SCRIPT_ALIASES = {'beta': 'beta_md'}\n"
        "def script_name(command):\n"
        "    return _SCRIPT_ALIASES.get(command, command)\n",
        encoding="utf-8")
    fake_file = repo / "scripts" / "cmd_ref.py"
    fake_file.parent.mkdir(parents=True)
    fake_file.write_text("", encoding="utf-8")

    for key in ("omni_md_toolkit", "omni_md_toolkit.cli"):
        monkeypatch.delitem(sys.modules, key, raising=False)
    monkeypatch.setattr(cmd_ref_mod, "__file__", str(fake_file))
    monkeypatch.setattr(cmd_ref_mod.importlib, "import_module",
                        lambda *a, **k: (_ for _ in ()).throw(ImportError("no package")))
    try:
        loaded = cmd_ref_mod.load_cli_module()
        assert loaded.COMMANDS == {"alpha": "千问", "beta": "二问"}
        assert loaded.script_name("beta") == "beta_md"
        assert cmd_ref_mod.get_version(loaded) == "3.2.1"
    finally:
        sys.modules.pop("omni_md_toolkit.cli", None)
        sys.modules.pop("omni_md_toolkit", None)
