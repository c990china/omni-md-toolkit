# -*- coding: utf-8 -*-
"""omni-md-toolkit 命令行入口：``omni-md-toolkit <子命令> [参数…]``。

14 个脚本保持「独立脚本」形态（仓库的 ``scripts/*.py``，仍可 ``python scripts/xxx.py`` 直接运行，
彼此按同目录文件路径互相加载）。本入口只做一件事：把子命令名映射到对应脚本，
用 runpy 以 ``__main__`` 身份执行——参数原样透传，退出码原样返回
（各脚本的退出码有含义：0 成功 / 1 失败 / 2 待当前模型接手 / 3 门禁不可信等）。
"""
import argparse
import runpy
import sys
from pathlib import Path

from . import __version__

# 子命令名 -> 一句话说明（顺序即 `omni-md-toolkit list` 的输出顺序）
COMMANDS = {
    "convert": "单文件统一入口：任意格式 → 同名 .md（转换 → 自整理 → 清理 → 门禁）",
    "pipeline": "目录级批量流水线（转换 → 自整理 → 清理 → 门禁 → 汇总报告）",
    "md_reorganizer": "版式自整理内核：断行、标题层级、表格保护与修补（幂等）",
    "md_lint": "质量门禁：34 条规则的只读体检，E/W/I 三级（--json 机器可读）",
    "fix_tables": "Markdown 表格事后修复（默认只预览，--apply 才写盘）",
    "ad_clean": "广告与水印清理（文字型自动；图片型由当前模型看图后按清单删除）",
    "docx_merge_table": "DOCX → Markdown：合并单元格精准还原 + 图片落盘",
    "docx_pptx_to_md": "DOCX / PPTX → Markdown（PPT 含演讲者备注同页抽取）",
    "doc_to_docx": "旧版 .doc 经 Word COM 转 .docx（仅 Windows + Word）",
    "extract_text_pdf": "文本型 PDF 原生分栏抽取（多栏、编号标题定级）",
    "kindle_to_md": "Kindle 电子书（azw3 / mobi / kf8 / epub）本地原生解包抽取",
    "ocr_llm": "扫描件 / 图片：渲染页面并交作业单，由当前模型看图写稿（不做 OCR）",
    "media_extract": "跨格式图片抽离落盘 + alt 作业单",
    "llm_review": "语义核对作业单：列出需按原文核对的点，交给当前模型处理",
    "mcp": "MCP stdio 服务（逐行 NDJSON 的 JSON-RPC 2.0，暴露 convert/lint/reorganize/fix_tables/ad_clean）",
}

# 子命令名与脚本文件名不一致时的映射（默认 <子命令>.py）
_SCRIPT_FILE_OVERRIDES = {"mcp": "mcp_server.py"}

_SCRIPTS_MARKERS = ("convert.py", "pipeline.py")


def script_filename(command):
    """子命令名 -> scripts/ 下的脚本文件名。"""
    return _SCRIPT_FILE_OVERRIDES.get(command, command + ".py")


def scripts_dir() -> Path:
    """定位脚本目录。两种布局，按顺序探测：

    * 源码仓库 / 可编辑安装：``<仓库根>/scripts``
    * 正式安装（pip）：随包安装的 ``omni_md_toolkit/scripts``（见 pyproject 的 force-include）
    """
    pkg_dir = Path(__file__).resolve().parent
    for cand in (pkg_dir.parent.parent / "scripts", pkg_dir / "scripts"):
        if all((cand / m).is_file() for m in _SCRIPTS_MARKERS):
            return cand
    raise FileNotFoundError(
        "找不到 omni-md-toolkit 的脚本目录，安装可能已损坏。"
        "请重新安装：pip install --force-reinstall omni-md-toolkit")


def _epilog() -> str:
    width = max(map(len, COMMANDS))
    lines = ["子命令："] + [f"  {name:<{width}}  {desc}" for name, desc in COMMANDS.items()]
    lines += [
        "",
        "示例：",
        '  omni-md-toolkit convert "报告.docx"',
        '  omni-md-toolkit pipeline "D:\\待处理文档" --skip-exists',
        '  omni-md-toolkit md_lint "a.md" --source "a.docx" --json',
        "",
        "子命令的参数原样透传给对应脚本：`omni-md-toolkit <command> --help` 查看其用法。",
    ]
    return "\n".join(lines)


def _utf8_stdio():
    """把 stdout / stderr 统一成 UTF-8（与各脚本自身的做法一致）。

    Windows 上输出一旦被管道或重定向捕获，默认编码是本地代码页（英文系统 cp1252、中文系统 cp936）。
    入口自己的输出（帮助、`list`、参数报错）全含中文，在 cp1252 下会直接
    UnicodeEncodeError；各脚本写到 stderr 的中文则会变成 \\uXXXX 转义。
    交互式终端走宽字符 API，本来就是 UTF-8，这里等于空操作。
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def main(argv=None):
    _utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog="omni-md-toolkit",
        description="全能通用 Markdown 转换工具包：把任意文档转成干净、合规、可人工审阅的 Markdown。",
        epilog=_epilog(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version",
                        version="omni-md-toolkit " + __version__)
    parser.add_argument("command", choices=[*COMMANDS, "list"], metavar="command",
                        help="子命令（见下方列表；list 列出全部子命令）")
    parser.add_argument("args", nargs=argparse.REMAINDER, metavar="...",
                        help="透传给子命令的参数")
    ns = parser.parse_args(argv)

    if ns.command == "list":
        width = max(map(len, COMMANDS))
        for name, desc in COMMANDS.items():
            print(f"{name:<{width}}  {desc}")
        return 0

    script = scripts_dir() / script_filename(ns.command)
    sys.argv = [str(script), *ns.args]
    runpy.run_path(str(script), run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
