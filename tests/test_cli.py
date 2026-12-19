"""命令行入口：子命令分发、参数透传、退出码透传。"""
import re
import subprocess
import sys
from pathlib import Path

from conftest import ALL_SCRIPTS

from omni_md_toolkit import __version__, cli

REPO_ROOT = Path(__file__).resolve().parents[1]
RULE_LINE = re.compile(r"^[EWI]-[A-Z]{2,4}-\d{2}\s", re.M)      # 规则码如 E-LOSS-01 / W-PG-03 / I-IMG-05


def run_cli(*args, cwd=None):
    """以 python -m omni_md_toolkit 方式运行，返回 CompletedProcess（输出按 UTF-8 解码）。"""
    r = subprocess.run([sys.executable, "-m", "omni_md_toolkit", *args],
                       capture_output=True, cwd=cwd, check=False)
    r.out = r.stdout.decode("utf-8", "replace")
    r.err = r.stderr.decode("utf-8", "replace")
    return r


# ---------------------------------------------------------------- 子命令表与脚本目录

def test_every_command_has_a_script():
    scripts = cli.scripts_dir()
    assert sorted(cli.COMMANDS) == sorted(ALL_SCRIPTS)
    for name in cli.COMMANDS:
        assert (scripts / f"{name}.py").is_file(), name


def test_scripts_dir_is_found_from_installed_layout():
    # 无论源码布局还是 pip 安装布局，都必须能定位到脚本目录
    d = cli.scripts_dir()
    assert (d / "convert.py").is_file() and (d / "md_lint.py").is_file()


def test_version_matches_pyproject():
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)
    assert m and m.group(1) == __version__


# ---------------------------------------------------------------- 顶层命令

def test_version_flag():
    r = run_cli("--version")
    assert r.returncode == 0
    assert f"omni-md-toolkit {__version__}" in r.out


def test_help_lists_every_command():
    r = run_cli("--help")
    assert r.returncode == 0
    for name in cli.COMMANDS:
        assert name in r.out, name
    assert "--help" in r.out            # 提示子命令的 --help 可查


def test_list_prints_every_command_with_description():
    r = run_cli("list")
    assert r.returncode == 0
    names = [line.split()[0] for line in r.out.splitlines() if line.strip()]
    assert names == list(cli.COMMANDS)
    assert all(line.split(None, 1)[1] for line in r.out.splitlines() if line.strip())   # 每条都带说明


def test_unknown_command_exits_2():
    r = run_cli("no-such-command")
    assert r.returncode == 2
    assert "invalid choice" in r.err and "convert" in r.err       # 报错里列出可选命令


def test_missing_command_exits_2():
    r = run_cli()
    assert r.returncode == 2
    assert "command" in r.err


# ---------------------------------------------------------------- 参数与退出码透传

def test_passes_help_through_to_script():
    r = run_cli("md_lint", "--help")
    assert r.returncode == 0
    for flag in ("--list-rules", "--json", "--source", "--fail-on"):
        assert flag in r.out, flag          # 是脚本自己的帮助，不是顶层的


def test_passes_arguments_through_to_script():
    r = run_cli("md_lint", "--list-rules")
    assert r.returncode == 0
    assert len(RULE_LINE.findall(r.out)) == 34          # README：34 条规则 = 7 E + 23 W + 4 I


def test_exit_code_passes_through(tmp_path):
    r = run_cli("md_lint", str(tmp_path / "missing.md"))     # md_lint：找不到文件 → 3
    assert r.returncode == 3
    assert "未找到任何 .md" in r.err


def test_option_after_command_is_not_eaten_by_top_level(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("# 标题\n\n正文。\n", encoding="utf-8")
    r = run_cli("md_lint", str(md), "--json")
    assert r.returncode == 0
    assert '"summary"' in r.out and '"E": 0' in r.out
