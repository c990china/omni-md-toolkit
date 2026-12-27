"""命令行入口：子命令分发、参数透传、退出码透传。"""
import os
import re
import subprocess
import sys
from pathlib import Path

from conftest import ALL_SCRIPTS

from omni_md_toolkit import __version__, cli

REPO_ROOT = Path(__file__).resolve().parents[1]
RULE_LINE = re.compile(r"^[EWI]-[A-Z]{2,4}-\d{2}\s", re.M)      # 规则码如 E-LOSS-01 / W-PG-03 / I-IMG-05


def run_cli(*args, cwd=None, io_encoding=None):
    """以 python -m omni_md_toolkit 方式运行，返回 CompletedProcess（输出按 UTF-8 解码）。

    io_encoding：显式指定子进程的管道编码，用来模拟非 UTF-8 的 Windows 控制台（如 cp1252）。
    本机若设了 PYTHONUTF8=1 就永远暴露不出编码问题，所以回归用例必须显式传这个参数。
    """
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    if io_encoding:
        env["PYTHONIOENCODING"] = io_encoding
    r = subprocess.run([sys.executable, "-m", "omni_md_toolkit", *args],
                       capture_output=True, cwd=cwd, env=env, check=False)
    r.out = r.stdout.decode("utf-8", "replace")
    r.err = r.stderr.decode("utf-8", "replace")
    return r


# ---------------------------------------------------------------- 子命令表与脚本目录

def test_every_command_has_a_script():
    scripts = cli.scripts_dir()
    assert sorted(cli.script_name_for(name) for name in cli.COMMANDS) == sorted(ALL_SCRIPTS)
    for name in cli.COMMANDS:
        assert (scripts / f"{cli.script_name_for(name)}.py").is_file(), name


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


# ---------------------------------------------------------------- 非 UTF-8 控制台（回归）

def test_entry_point_output_survives_non_utf8_console(tmp_path):
    """回归：英文 Windows 上输出被管道捕获时编码是 cp1252，含中文的帮助 / list / 报错曾直接崩溃。"""
    r = run_cli("--help", io_encoding="cp1252")
    assert r.returncode == 0 and "全能通用" in r.out
    r = run_cli("list", io_encoding="cp1252")
    assert r.returncode == 0 and "单文件统一入口" in r.out          # 中文原样输出，而不是 ? 或 \uXXXX
    r = run_cli("no-such-command", io_encoding="cp1252")
    assert r.returncode == 2 and "invalid choice" in r.err
    for r in (run_cli("--help", io_encoding="cp1252"), run_cli("list", io_encoding="cp1252"),
              run_cli("no-such-command", io_encoding="cp1252")):
        assert "UnicodeEncodeError" not in r.err and "\\u" not in r.err


def test_script_stderr_is_not_escaped_under_non_utf8_console(tmp_path):
    """回归：md_lint 只设了 stdout 时，stderr 里的中文变成 \\uXXXX 转义。"""
    r = run_cli("md_lint", str(tmp_path / "missing.md"), io_encoding="cp1252")
    assert r.returncode == 3
    assert "未找到任何 .md" in r.err and "\\u" not in r.err


# ---------------------------------------------------------------- CLI 边界与干净报错

def test_md_reorganizer_missing_and_directory_input_clean_error(tmp_path):
    r = run_cli("md_reorganizer", str(tmp_path / "missing.md"))
    assert r.returncode == 1
    assert "文件不存在" in r.err and "Traceback" not in r.err

    d = tmp_path / "subdir"
    d.mkdir()
    r = run_cli("md_reorganizer", str(d))
    assert r.returncode == 1
    assert "不是文件" in r.err and "Traceback" not in r.err


def test_md_reorganizer_invalid_utf8_clean_error(tmp_path):
    bad = tmp_path / "bad.md"
    payload = b"\xff\xfe\x00broken"
    bad.write_bytes(payload)
    r = run_cli("md_reorganizer", str(bad))
    assert r.returncode == 1
    assert "UTF-8" in r.err and "Traceback" not in r.err
    assert bad.read_bytes() == payload


def test_md_reorganizer_empty_input_clean_error(tmp_path):
    empty = tmp_path / "empty.md"
    empty.write_text("", encoding="utf-8")
    r = run_cli("md_reorganizer", str(empty))
    assert r.returncode == 1
    assert "为空" in r.err and "Traceback" not in r.err
    assert empty.read_text(encoding="utf-8") == ""


def test_md_reorganizer_output_dir_and_bad_flag_clean_error(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("# 标题\n\n正文。\n", encoding="utf-8")
    r = run_cli("md_reorganizer", str(md), "-o", str(tmp_path))
    assert r.returncode == 1
    assert "输出路径是目录" in r.err and "Traceback" not in r.err

    r = run_cli("md_reorganizer", str(md), "--no-such-flag")
    assert r.returncode == 2
    assert "unrecognized arguments" in r.err and "Traceback" not in r.err


def test_convert_missing_input_clean_error_exits_2(tmp_path):
    r = run_cli("convert", str(tmp_path / "missing.docx"))
    assert r.returncode == 2
    assert "源文件不存在" in r.err and "Traceback" not in r.err


def test_fix_tables_invalid_encoding_returns_nonzero_without_traceback(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00broken")
    r = run_cli("fix_tables", str(bad))
    assert r.returncode == 1
    assert "UnicodeDecodeError" in r.err and "Traceback" not in r.err


def test_ad_clean_invalid_encoding_returns_nonzero_without_traceback(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00broken")
    r = run_cli("ad_clean", str(bad))
    assert r.returncode == 1
    assert "处理失败" in r.err and "Traceback" not in r.err


def test_cli_wraps_uncaught_script_exception_without_traceback(tmp_path, monkeypatch, capsys):
    for name in ("convert.py", "pipeline.py"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "md_reorganizer.py").write_text(
        'raise RuntimeError("boom")\n', encoding="utf-8")
    monkeypatch.setattr(cli, "scripts_dir", lambda: tmp_path)
    rc = cli.main(["md_reorganizer"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "RuntimeError" in captured.err and "boom" in captured.err
    assert "Traceback" not in captured.err
