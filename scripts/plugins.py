# -*- coding: utf-8 -*-
"""插件子命令：列出内置子命令与第三方 entry point 插件，并调用插件。

用法：
    python scripts/plugins.py list
    python scripts/plugins.py list --json
    python scripts/plugins.py run <plugin-name> [args...]

退出码：0 成功；1 插件未找到/导入或执行失败；2 参数用法错误。
"""
import argparse
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
# 源码仓库布局：优先用本仓库 src/，避免环境里指向其它目录的旧可编辑安装抢先
_SRC = os.path.abspath(os.path.join(HERE, "..", "src"))
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)
from omni_md_toolkit.cli import COMMANDS  # noqa: E402
from omni_md_toolkit.plugins import list_plugins, load_plugin  # noqa: E402

USAGE = """\
用法：
  plugins list [--json]            列出内置子命令 + 已发现插件
  plugins run <name> [args...]     调用插件（插件签名 main(argv: list[str]) -> int）
"""


def _die(msg):
    print(f"错误：{msg}", file=sys.stderr)
    return 1


def _builtin_rows():
    return [{"name": name, "description": desc} for name, desc in COMMANDS.items()]


def cmd_list(argv):
    p = argparse.ArgumentParser(prog="plugins list", description="列出内置子命令与已发现插件")
    p.add_argument("--json", action="store_true", help="输出结构化 JSON")
    ns = p.parse_args(argv)

    builtins = _builtin_rows()
    plugins = list_plugins()

    if ns.json:
        payload = {"builtin": builtins, "plugins": plugins}
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0

    width = max([len("名称"), *(len(r["name"]) for r in builtins)])
    print(f"{'内置子命令':<8}  {'名称':<{width}}  说明")
    for row in builtins:
        print(f"{'builtin':<8}  {row['name']:<{width}}  {row['description']}")
    print()
    print(f"{'插件':<8}  {'名称':<{width}}  来源 / 状态")
    if not plugins:
        print("（未发现插件）")
    for row in plugins:
        status = f"ERROR: {row['error']}" if row.get("error") else (row.get("module") or "")
        dist = row.get("dist")
        if dist:
            status = f"{status} ({dist})" if status else dist
        name = row.get("name") or ""
        print(f"{'plugin':<8}  {name:<{width}}  {status}")
    return 0


def cmd_run(argv):
    if not argv:
        sys.stderr.write(USAGE)
        return 2
    name, plugin_args = argv[0], list(argv[1:])
    try:
        fn = load_plugin(name)
    except ValueError as exc:
        return _die(str(exc))
    try:
        result = fn(plugin_args)
    except KeyboardInterrupt:
        sys.stderr.write("\n[已中断]\n")
        return 130
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        sys.stderr.write(f"[错误] 插件 {name}: {code}\n")
        return 1
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[错误] 插件 {name} 执行失败：{type(exc).__name__}: {exc}\n")
        return 1
    if result is None:
        return 0
    if isinstance(result, int):
        return result
    sys.stderr.write(f"[错误] 插件 {name} 返回值不是整数：{type(result).__name__}\n")
    return 1


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        sys.stdout.write(USAGE)
        return 0 if args else 2
    sub, rest = args[0], args[1:]
    if sub == "list":
        return cmd_list(rest)
    if sub == "run":
        return cmd_run(rest)
    sys.stderr.write(f"错误：未知子命令 {sub}\n{USAGE}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
