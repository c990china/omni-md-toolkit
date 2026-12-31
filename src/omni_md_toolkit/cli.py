# -*- coding: utf-8 -*-
"""omni-md-toolkit 命令行入口：``omni-md-toolkit <子命令> [参数…]``。

25 个脚本保持「独立脚本」形态（仓库的 ``scripts/*.py``，仍可 ``python scripts/xxx.py`` 直接运行，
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
    "ingest": "增量摄取清单：按 sha256 只对新增 / 变更的 Markdown 重新分块或触发回调",
    "bundle_export": "离线打包导出：Markdown 与引用资源打 ZIP + checksums.json 哈希校验",
    "md_reorganizer": "版式自整理内核：断行、标题层级、表格保护与修补（幂等）",
    "md_lint": "质量门禁：41 条规则的只读体检，E/W/I 三级（--json 机器可读）",
    "fix_tables": "Markdown 表格事后修复（默认只预览，--apply 才写盘）",
    "ad_clean": "广告与水印清理（文字型自动；图片型由当前模型看图后按清单删除）",
    "docx_merge_table": "DOCX → Markdown：合并单元格精准还原 + 图片落盘",
    "docx_pptx_to_md": "DOCX / PPTX → Markdown（PPT 含演讲者备注同页抽取）",
    "doc_to_docx": "旧版 .doc 经 Word COM 转 .docx（仅 Windows + Word）",
    "extract_text_pdf": "文本型 PDF 原生分栏抽取（多栏、编号标题定级）",
    "kindle_to_md": "Kindle 电子书（azw3 / mobi / kf8 / epub）本地原生解包抽取",
    "ocr_llm": "扫描件 / 图片：渲染页面并交作业单，由当前模型看图写稿（不做 OCR）",
    "media_extract": "跨格式图片抽离落盘 + alt 作业单",
    "html_to_md": "HTML → Markdown（纯标准库，正文抽取 / 链接转绝对 / 去图片）",
    "llm_review": "语义核对作业单：列出需按原文核对的点，交给当前模型处理",
    "md2html": "反向转换：Markdown → 自包含单文件 HTML（目录 / 表格 / 代码 / 图片内联）",
    "md2docx": "反向转换：Markdown → Word (.docx)（标题样式 / 表格 / 代码 / 图片）",
    "doctor": "环境自检：Python 版本、关键依赖、Word COM、目录可写性（--json 机器可读）",
    "completion": "生成 Shell 补全脚本（bash / zsh / powershell）",
    "eml_to_md": "EML 邮件 → Markdown：邮件头 + 正文 + 附件清单（--save-attachments 可选落盘）",
    "subtitle_to_md": "SRT / WebVTT 字幕 → Markdown（带时间戳清单或 --merge-gap 合并段落）",
    "ipynb_to_md": "Jupyter Notebook → Markdown（markdown + 代码块，可选输出/图片落盘）",
    "structured_to_md": "JSON / XML / YAML → Markdown（对象转标题树，数组对象转表格）",
    "chunk": "RAG 分块：Markdown → JSONL 分块（heading/chars/token，中文感知断块）",
    "jsonl": "记录导出：Markdown 按标题切段 → JSONL 记录（heading/level/行号，可带 frontmatter meta）",
    "adoc_to_md": "AsciiDoc (.adoc) → Markdown（标题/列表/代码块/表格/引用/行内格式）",
    "org_to_md": "Org-mode (.org) → Markdown（标题/列表/代码块/表格/元数据 frontmatter）",
    "search_md": "本地全文检索：目录/文件大小写不敏感、正则、整词查找（纯标准库）",
    "corpus_stats": "语料统计：md 语料目录总览（规模、结构、质量、语言占比、分块预览）",
    "frontmatter": "YAML frontmatter 读写与校验（get/set/check，纯标准库）",
    "toc": "生成 Markdown 目录（GitHub 风格锚点，支持深度与有序列表）",
    "split": "按指定标题级别把 Markdown 拆成多个文件（可生成 index.md）",
    "merge": "按顺序合并多个 Markdown（空行分隔，可选目录与标题）",
    "dedupe": "语料近重复检测：SimHash/MinHash 聚类找重复 Markdown（默认只读干跑）",
    "bm25": "内置 BM25 检索：Markdown 语料关键词相关性打分排序（中文 bigram / 英文词）",
    "table_extract": "Markdown 表格结构化抽取：GFM → JSON / CSV",
    "meta_extract": "文档元数据启发式抽取：标题、作者、日期、关键词、语言",
    "normalize": "中文 Markdown 规范化：全角/弯引号/标点/零宽/空白（默认只预览，--apply 写盘）",
    "config": "统一配置文件 .omni.toml：查看生效配置与校验语法/未知键",
    "dir_tree": "目录树与文件清单：可视化目录树 + 逐文件大小/时间/扩展名/sha256，支持 JSON/CSV 导出",
    "link_audit": "Markdown 链接与资源完整性检查及安全修复（锚点/引用/外部 URL）",
    "fts_index": "离线 SQLite FTS5 全文索引：增量构建、关键词检索与统计（纯标准库）",
    "cmd_ref": "CLI 命令参考文档导出：Markdown / roff man / JSON，支持 --check 漂移校验",
    "feed_gen": "Markdown 语料订阅源生成：按 frontmatter 生成 RSS 2.0 / Atom 1.0 XML",
    "wiki_graph": "Markdown 知识库反链图：解析文档间链接，导出 backlinks.json 与 Graphviz DOT",
    "doc_contract": "文档契约合规检查：按契约 JSON 校验章节结构、标题层级与 frontmatter（--strict 门禁）",
    "serve": "本地 HTTP API：纯标准库 JSON 服务（convert / lint / fix_tables / reorganize）",
    "redact": "入库前脱敏：扫描密钥/个人信息并打码（默认预览，--apply 写回，--json 报告）",
    "xlsx_to_md": "XLSX → Markdown：纯标准库解析 OOXML，多表 / 合并单元格 / 日期 / JSON",
    "mcp": "MCP stdio 服务（逐行 NDJSON 的 JSON-RPC 2.0，暴露 convert/lint/reorganize/fix_tables/ad_clean）",
    "watch": "目录监听增量转换：源文件增改删自动重转（sha256 清单，--once 可脚本化）",
    "eval_retrieval": "检索评估：内置 substring/lexical 基线检索器，输出 hit@k / recall@k / MRR / NDCG@k",
    "release_notes": "版本一致性与发布说明：从 CHANGELOG 抽取版本段，--check 校验版本号三处一致",
    "plugins": "插件机制：列出内置子命令与第三方 entry point 插件，并调用插件",
    "snippets": "代码块抽取：列出/导出 Markdown 围栏代码块，可选 Python 语法检查",
    "hybrid": "混合检索：词法 + 短语 + 可选向量召回，RRF / 线性融合（纯标准库）",
    "md_diff": "Markdown 结构差异：比较两文件的标题/文本/代码块/表格/链接变化",
    "bench": "性能基准套件：转换 / 分块 / 检索 / 体检（合成语料可复现，Markdown 报告）",
    "package_check": "打包前自检：元数据、README、版本一致性与超大跟踪文件（--json 机器可读）",
    "report": "单文件 HTML 报告：汇总 md_lint / corpus_stats / eval 结果（可离线打开）",
    "name_norm": "批量文件名规范化与碰撞检测：全半角/非法字符/分隔符/大小写/长度（默认 dry-run）",
    "site_map": "目录级站点地图：扫描 Markdown 目录生成 sitemap.xml 与 nav.json（标题树 / 链接 / slug）",
}

# 子命令名与脚本文件名不一致时的映射（脚本仍保持 toc_md.py / split_md.py / merge_md.py 独立形态）
_SCRIPT_ALIASES = {
    "toc": "toc_md",
    "split": "split_md",
    "merge": "merge_md",
    "jsonl": "jsonl_export",
    "config": "config_md",
    "serve": "serve_http",
    "redact": "redact_md",
    "mcp": "mcp_server",
    "watch": "watch_md",
    "eval": "eval_retrieval",
    "snippets": "snippet_extract",
    "hybrid": "hybrid_search",
    "bench": "bench_md",
    "report": "report_md",
}


_SCRIPTS_MARKERS = ("convert.py", "pipeline.py")


def script_name(command):
    """子命令对应的脚本文件名（不含 .py）。"""
    return _SCRIPT_ALIASES.get(command, command)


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
    parser.add_argument("command", choices=[*COMMANDS, *_SCRIPT_ALIASES, "list"],
                        metavar="command",
                        help="子命令（见下方列表；list 列出全部子命令）")
    parser.add_argument("args", nargs=argparse.REMAINDER, metavar="...",
                        help="透传给子命令的参数")
    ns = parser.parse_args(argv)

    if ns.command == "list":
        width = max(map(len, COMMANDS))
        for name, desc in COMMANDS.items():
            print(f"{name:<{width}}  {desc}")
        return 0

    try:
        script = scripts_dir() / (script_name(ns.command) + ".py")
    except FileNotFoundError as exc:
        sys.stderr.write(f"[错误] {exc}\n")
        return 1
    if not script.is_file():
        sys.stderr.write(f"[错误] 子命令脚本不存在：{script}\n")
        return 1

    saved_argv = sys.argv
    sys.argv = [str(script), *ns.args]
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        sys.stderr.write(f"[错误] {ns.command}: {code}\n")
        return 1
    except KeyboardInterrupt:
        sys.stderr.write("\n[已中断]\n")
        return 130
    except BrokenPipeError:
        return 1
    except UnicodeError as exc:
        sys.stderr.write(f"[错误] {ns.command} 编码错误：{exc}\n")
        return 1
    except OSError as exc:
        sys.stderr.write(f"[错误] {ns.command} 执行失败：{exc}\n")
        return 1
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[错误] {ns.command} 异常终止：{type(exc).__name__}: {exc}\n")
        return 1
    finally:
        sys.argv = saved_argv
    return 0


if __name__ == "__main__":
    sys.exit(main())

