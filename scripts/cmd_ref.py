# -*- coding: utf-8 -*-
"""omni-md-toolkit 命令参考文档导出（cmd_ref）。

用法：
  python scripts/cmd_ref.py                          # Markdown 输出到 stdout
  python scripts/cmd_ref.py --format man -o out.1
  python scripts/cmd_ref.py --format json --commands toc,split
  python scripts/cmd_ref.py --check docs/CMD_REF.md  # 文档漂移校验

纯标准库实现：只读 cli.COMMANDS 与各脚本的 --help，不修改任何现有脚本。
"""
import argparse
import difflib
import importlib
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

DEFAULT_HELP_TIMEOUT = 10.0
FORMATS = ("md", "man", "json")
ROFF_DIRECTIVES = (".TH", ".SH", ".TP", ".B", ".RI", ".SS")
_OPTION_LINE_RE = re.compile(r"^\s{2,}(-\S.*?)(?:\s{2,}.*)?$")
_SECTION_HEADER_RE = re.compile(r"^\S.*:$")


class CmdRefError(Exception):
    """可预期的用户级错误：中文提示、退出码 1、不直出 traceback。"""


def _load_module_from_path(name, path, package=False):
    kwargs = {}
    if package:
        kwargs["submodule_search_locations"] = [str(path.parent)]
    spec = importlib.util.spec_from_file_location(name, str(path), **kwargs)
    if spec is None or spec.loader is None:
        raise CmdRefError(f"无法从文件加载模块：{path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001
        sys.modules.pop(name, None)
        raise CmdRefError(f"加载命令行模块失败：{path}（{exc}）") from None
    return module


def load_cli_module():
    """优先导入已安装包；未安装时按 __file__ 定位仓库内 src/omni_md_toolkit/cli.py。"""
    try:
        return importlib.import_module("omni_md_toolkit.cli")
    except Exception:
        pass

    cli_path = Path(__file__).resolve().parents[1] / "src" / "omni_md_toolkit" / "cli.py"
    if not cli_path.is_file():
        raise CmdRefError(
            "找不到 omni_md_toolkit 命令行模块：既无法导入 omni_md_toolkit.cli，"
            f"也不存在 {cli_path}")
    pkg_dir = cli_path.parent
    pkg_name = "omni_md_toolkit"
    if pkg_name not in sys.modules:
        init = pkg_dir / "__init__.py"
        pkg_spec = importlib.util.spec_from_file_location(
            pkg_name, str(init if init.is_file() else cli_path),
            submodule_search_locations=[str(pkg_dir)])
        if pkg_spec is None or pkg_spec.loader is None:
            raise CmdRefError(f"无法加载命令行模块：{cli_path}")
        pkg_module = importlib.util.module_from_spec(pkg_spec)
        sys.modules[pkg_name] = pkg_module
        if init.is_file():
            try:
                pkg_spec.loader.exec_module(pkg_module)
            except Exception as exc:  # noqa: BLE001
                sys.modules.pop(pkg_name, None)
                raise CmdRefError(f"加载命令行模块失败：{init}（{exc}）") from None
    try:
        return _load_module_from_path(f"{pkg_name}.cli", cli_path)
    except CmdRefError:
        raise


def resolve_scripts_dir(cli_mod):
    if hasattr(cli_mod, "scripts_dir"):
        try:
            scripts_dir = Path(cli_mod.scripts_dir())
        except FileNotFoundError as exc:
            raise CmdRefError(f"找不到脚本目录：{exc}") from None
        except Exception as exc:  # noqa: BLE001
            raise CmdRefError(f"定位脚本目录失败：{exc}") from None
    else:
        scripts_dir = Path(__file__).resolve().parent
    if not scripts_dir.is_dir():
        raise CmdRefError(f"脚本目录不存在：{scripts_dir}")
    return scripts_dir


def get_version(cli_mod):
    version = getattr(cli_mod, "__version__", None)
    if not version:
        pkg_name = getattr(cli_mod, "__package__", "") or ""
        pkg = sys.modules.get(pkg_name)
        version = getattr(pkg, "__version__", None)
    if not version:
        try:
            version = getattr(importlib.import_module("omni_md_toolkit"), "__version__", None)
        except Exception:
            version = None
    return str(version) if version else "unknown"


def select_commands(cli_mod, commands_arg):
    commands = cli_mod.COMMANDS
    if commands_arg is None:
        return list(commands)
    selected = []
    for raw in commands_arg.split(","):
        name = raw.strip()
        if not name:
            raise CmdRefError("--commands 含空项，请用逗号分隔的子命令名，例如 --commands toc,split")
        if name not in commands:
            raise CmdRefError(f"未知子命令：{name}")
        if name not in selected:
            selected.append(name)
    if not selected:
        raise CmdRefError("--commands 不能为空")
    return selected


def normalize_help(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def parse_usage(help_text):
    if not help_text:
        return ""
    lines = help_text.split("\n")
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.lower().startswith("usage:"):
            parts = [stripped.split(":", 1)[1].strip()]
            j = idx + 1
            while j < len(lines) and lines[j].strip() and lines[j][:1] in (" ", "\t"):
                parts.append(lines[j].strip())
                j += 1
            return " ".join(part for part in parts if part)
    return ""


def parse_options(help_text):
    if not help_text:
        return []
    options = []
    in_options = False
    for line in help_text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^(options|optional arguments):$", stripped, re.IGNORECASE):
            in_options = True
            continue
        if in_options and not line[:1].isspace() and _SECTION_HEADER_RE.match(stripped):
            break
        if not in_options or not line[:1].isspace():
            continue
        match = _OPTION_LINE_RE.match(line)
        if match:
            option = match.group(1).strip()
            if option and option not in options:
                options.append(option)
    return options


def child_env():
    return {key: value for key, value in os.environ.items()
            if not key.upper().startswith("PYTHON")}


def collect_help(script_path, timeout):
    """返回 (usage, options, help_text, warning)；失败时降级为空并在 warning 说明原因。"""
    try:
        proc = subprocess.run(
            [sys.executable, str(script_path), "--help"],
            capture_output=True, timeout=timeout, env=child_env(), check=False)
    except subprocess.TimeoutExpired:
        return "", [], "", f"采集 --help 超时（{timeout:g} 秒）"
    except OSError as exc:
        return "", [], "", f"无法启动 --help 子进程：{exc}"
    if proc.returncode != 0:
        return "", [], "", f"--help 返回非零退出码 {proc.returncode}"
    raw = proc.stdout if proc.stdout is not None else b""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "", [], "", "--help 输出不是合法 UTF-8"
    help_text = normalize_help(text)
    return parse_usage(help_text), parse_options(help_text), help_text, ""


def build_entries(cli_mod, scripts_dir, names, timeout, offline, include_aliases):
    alias_map = getattr(cli_mod, "_SCRIPT_ALIASES", {}) or {}
    script_paths = {}
    for name in names:
        script = cli_mod.script_name(name)
        path = scripts_dir / f"{script}.py"
        if not path.is_file():
            raise CmdRefError(f"子命令 {name} 的脚本不存在：{path}")
        script_paths[name] = path

    entries = []
    warnings = []
    for name in names:
        script = cli_mod.script_name(name)
        description = cli_mod.COMMANDS[name]
        if include_aliases and name in alias_map:
            description = f"{description}（脚本映射：{name}→{alias_map[name]}）"
        if offline:
            usage, options, help_text, warning = "", [], "", ""
        else:
            usage, options, help_text, warning = collect_help(script_paths[name], timeout)
        if warning:
            warnings.append((name, warning))
        entries.append({
            "name": name,
            "script": script,
            "description": description,
            "usage": usage,
            "options": options,
            "help_text": help_text,
        })
    return entries, warnings


def _md_cell(text):
    return str(text).replace("|", "\\|").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def render_markdown(entries):
    lines = [
        "# omni-md-toolkit 命令参考",
        "",
        "## 命令总览",
        "",
        "| 子命令 | 脚本 | 一句话说明 |",
        "|---|---|---|",
    ]
    for entry in entries:
        lines.append(
            f"| {_md_cell(entry['name'])} | {_md_cell(entry['script'])} | "
            f"{_md_cell(entry['description'])} |")
    lines.append("")
    for entry in entries:
        lines.extend([f"## {entry['name']}", "", entry["description"], "", "```text"])
        if entry["help_text"]:
            lines.extend(entry["help_text"].split("\n"))
        lines.extend(["```", ""])
    return "\n".join(lines).rstrip("\n") + "\n"


def roff_escape(text):
    escaped = str(text).replace("\\", "\\\\").replace("-", "\\-")
    lines = []
    for line in escaped.split("\n"):
        if line.startswith(".") or line.startswith("'"):
            line = "\\" + line
        lines.append(line)
    return "\n".join(lines)


def render_man(entries):
    lines = [
        ".TH omni-md-toolkit 1",
        ".SH NAME",
        "omni-md-toolkit \\- 全能通用 Markdown 转换工具包命令参考",
        ".SH SYNOPSIS",
        ".B omni-md-toolkit",
        ".RI [ options ] command [ args ... ]",
        ".SH COMMANDS",
    ]
    for entry in entries:
        lines.extend([
            ".TP",
            f"\\fB{entry['name']}\\fP",
            roff_escape(entry["description"]),
        ])
    lines.append(".SH OPTIONS")
    for entry in entries:
        lines.append(f".SS {entry['name']}")
        body = entry["help_text"] if entry["help_text"] else entry["description"]
        lines.append(roff_escape(body))
    return "\n".join(lines).rstrip("\n") + "\n"


def render_json(entries, version):
    payload = {"version": version, "commands": entries}
    return json.dumps(payload, ensure_ascii=False) + "\n"


def count_diff_lines(actual_text, expected_text):
    actual = actual_text.splitlines()
    expected = expected_text.splitlines()
    matcher = difflib.SequenceMatcher(None, actual, expected)
    total = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            total += max(i2 - i1, j2 - j1)
    return total


def _parse_timeout(raw):
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        raise CmdRefError(f"--help-timeout 必须是正数，收到：{raw}") from None
    if not math.isfinite(timeout) or timeout <= 0:
        raise CmdRefError(f"--help-timeout 必须是正数，收到：{raw}")
    return timeout


def build_parser():
    parser = argparse.ArgumentParser(
        prog="cmd_ref.py",
        description="导出 omni-md-toolkit 全部子命令的命令参考文档（Markdown / man / JSON）")
    parser.add_argument("--format", default="md", metavar="md|man|json",
                        help="输出格式：md（默认）/ man / json")
    parser.add_argument("-o", "--output", metavar="FILE",
                        help="写入 UTF-8 文件（默认输出到 stdout）")
    parser.add_argument("--commands", metavar="NAME[,NAME...]",
                        help="只导出指定子命令（逗号分隔，保持给定顺序）")
    parser.add_argument("--help-timeout", default=str(DEFAULT_HELP_TIMEOUT), metavar="SEC",
                        help=f"单个脚本 --help 超时秒数（默认 {DEFAULT_HELP_TIMEOUT:g}）")
    parser.add_argument("--check", metavar="FILE",
                        help="只读校验 FILE 是否与当前生成内容逐字节一致")
    parser.add_argument("--include-aliases", action="store_true",
                        help="在说明中标注 _SCRIPT_ALIASES 脚本映射（如 toc→toc_md）")
    parser.add_argument("--offline", action="store_true",
                        help="不启动子进程采集 --help，只用 COMMANDS 的一句话说明")
    return parser


def run(args):
    if args.format not in FORMATS:
        raise CmdRefError(f"非法 --format 值：{args.format}（可选 md / man / json）")
    timeout = _parse_timeout(args.help_timeout)
    if args.check and args.output:
        raise CmdRefError("--check 与 -o 不能同时使用")
    check_path = Path(args.check) if args.check else None
    if check_path is not None:
        if not check_path.exists():
            raise CmdRefError(f"--check 文件不存在：{check_path}")
        if not check_path.is_file():
            raise CmdRefError(f"--check 路径不是文件：{check_path}")
    output_path = Path(args.output) if args.output else None
    if output_path is not None and output_path.exists() and output_path.is_dir():
        raise CmdRefError(f"输出路径是目录：{output_path}")

    cli_mod = load_cli_module()
    names = select_commands(cli_mod, args.commands)
    scripts_dir = resolve_scripts_dir(cli_mod)
    entries, warnings = build_entries(
        cli_mod, scripts_dir, names, timeout, args.offline, args.include_aliases)
    for name, warning in warnings:
        sys.stderr.write(f"[警告] {name}: {warning}\n")

    if args.format == "man":
        text = render_man(entries)
    elif args.format == "json":
        text = render_json(entries, get_version(cli_mod))
    else:
        text = render_markdown(entries)
    expected_bytes = text.encode("utf-8")

    if check_path is not None:
        try:
            actual_bytes = check_path.read_bytes()
        except OSError as exc:
            raise CmdRefError(f"读取 --check 文件失败：{check_path}（{exc}）") from None
        if actual_bytes == expected_bytes:
            sys.stdout.write("命令参考已是最新\n")
            return 0
        actual_text = actual_bytes.decode("utf-8", errors="replace")
        diff_lines = count_diff_lines(actual_text, text)
        sys.stdout.write(
            f"命令参考与 {check_path} 不一致：{diff_lines} 行差异。"
            f"请重新运行 cmd_ref -o {check_path}\n")
        return 1

    if output_path is not None:
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(expected_bytes)
        except OSError as exc:
            raise CmdRefError(f"写入输出文件失败：{output_path}（{exc}）") from None
        return 0

    sys.stdout.write(text)
    sys.stdout.flush()
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except CmdRefError as exc:
        sys.stderr.write(f"[错误] {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
