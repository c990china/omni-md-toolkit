# -*- coding: utf-8 -*-
"""统一配置文件（``.omni.toml``）子命令：查看与校验生效配置。

用法：
  python scripts/config_md.py show [--config PATH] [--json]
  python scripts/config_md.py validate [--config PATH] [--strict]

配置节：
  [defaults]  out_dir / lang / jobs / verbose
  [paths]     输入/输出路径别名（任意字符串键值）
  [lint]      fail_on = error / warning / none

生效顺序（低 → 高）：内置默认值 → 配置文件 → 环境变量
  OMNI_OUT_DIR / OMNI_LANG / OMNI_JOBS / OMNI_VERBOSE / OMNI_LINT_FAIL_ON

退出码：
  0 成功；1 配置无效（语法/类型错误，或 --strict 下存在未知键）
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    from omni_md_toolkit import config
except ImportError:
    _CONFIG_PATH = (Path(__file__).resolve().parent.parent
                    / "src" / "omni_md_toolkit" / "config.py")
    _spec = importlib.util.spec_from_file_location(
        "omni_md_toolkit_config_standalone", _CONFIG_PATH)
    config = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(config)


def _print_show(cfg):
    print("配置文件：%s" % (cfg.config_file if cfg.config_file else "（未找到，使用默认值）"))
    print("生效顺序：defaults → file → env")
    print()
    for section in ("defaults", "paths", "lint"):
        print("[%s]" % section)
        values = cfg.effective.get(section, {})
        if not values:
            print("  （空）")
            continue
        for key, value in values.items():
            print("  %s = %s" % (key, _fmt(value)))
        print()
    if cfg.env_data:
        print("环境变量覆盖：")
        for section, values in cfg.env_data.items():
            for key, value in values.items():
                print("  %s.%s = %s" % (section, key, _fmt(value)))
        print()
    if cfg.warnings:
        print("警告：")
        for msg in cfg.warnings:
            print("  - %s" % msg)
        print()
    if cfg.errors:
        print("错误：")
        for msg in cfg.errors:
            print("  - %s" % msg)


def _fmt(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if value == "":
        return '""'
    return str(value)


def _cmd_show(args):
    try:
        cfg = config.load_config(path=args.config)
    except config.ConfigError as exc:
        sys.stderr.write("[错误] %s\n" % exc)
        return 1
    if args.json:
        sys.stdout.write(json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2) + "\n")
    else:
        _print_show(cfg)
    return 0


def _cmd_validate(args):
    try:
        cfg = config.load_config(path=args.config)
    except config.ConfigError as exc:
        sys.stderr.write("[错误] %s\n" % exc)
        return 1
    if cfg.config_file is None:
        sys.stderr.write("[错误] 未找到配置文件：%s\n" % config.CONFIG_FILENAME)
        return 1
    for msg in cfg.errors:
        print("错误：%s" % msg)
    for msg in cfg.warnings:
        print("警告：%s" % msg)
    if cfg.errors:
        print("校验失败：%d 个错误，%d 个警告" % (len(cfg.errors), len(cfg.warnings)))
        return 1
    if cfg.warnings and args.strict:
        print("校验失败（--strict）：%d 个未知键/警告" % len(cfg.warnings))
        return 1
    if cfg.warnings:
        print("校验通过（%d 个警告）" % len(cfg.warnings))
    else:
        print("校验通过")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="config",
        description="查看 / 校验统一配置文件 .omni.toml（默认值 → 文件 → 环境变量）")
    ap.add_argument("--config", default=None, metavar="PATH", help="显式指定配置文件路径")
    sub = ap.add_subparsers(dest="subcommand", required=True)

    p_show = sub.add_parser("show", help="打印生效配置")
    p_show.add_argument("--config", default=argparse.SUPPRESS, metavar="PATH",
                        help="显式指定配置文件路径")
    p_show.add_argument("--json", action="store_true", help="输出 JSON")

    p_val = sub.add_parser("validate", help="校验语法、键名与取值")
    p_val.add_argument("--config", default=argparse.SUPPRESS, metavar="PATH",
                       help="显式指定配置文件路径")
    p_val.add_argument("--strict", action="store_true",
                       help="把未知键/警告当作失败（退出码 1）")

    args = ap.parse_args(argv)
    if args.subcommand == "show":
        return _cmd_show(args)
    return _cmd_validate(args)


if __name__ == "__main__":
    sys.exit(main())
