# -*- coding: utf-8 -*-
"""把 Markdown 切成 RAG-ready 分块（JSONL 输出），是 ``chunking`` 内核的独立脚本入口。

用法：
    python scripts/chunk.py input.md
    python scripts/chunk.py input.md -o chunks.jsonl --strategy heading --max-chars 2000
    python scripts/chunk.py input.md -o chunks.jsonl --meta meta.json --source report.md
    python scripts/chunk.py input.md --strategy token --max-tokens 400 --overlap-tokens 40
    python scripts/chunk.py input.md --tokenizer jieba   # 已安装 jieba 时按中文词边界断块

退出码：0 成功；1 输入/输出错误（文件不存在、非法 UTF-8、参数非法等），中文报错不直出 traceback。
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
from omni_md_toolkit.chunking import check_coverage, chunk_markdown  # noqa: E402


def build_parser():
    p = argparse.ArgumentParser(
        prog="chunk",
        description="把 Markdown 切成 RAG-ready 分块（JSONL：每行一个 chunk）",
    )
    p.add_argument("input", help="输入 Markdown 文件")
    p.add_argument("-o", "--output", default=None, help="输出 JSONL 路径（缺省打印到 stdout）")
    p.add_argument("--strategy", default="heading", choices=["heading", "chars", "token"],
                   help="分块策略：heading（默认）/ chars / token")
    p.add_argument("--max-chars", type=int, default=2000, help="字符上限（默认 2000）")
    p.add_argument("--max-tokens", type=int, default=600, help="近似 token 上限（默认 600）")
    p.add_argument("--overlap-chars", type=int, default=200, help="字符重叠量（默认 200）")
    p.add_argument("--overlap-tokens", type=int, default=0, help="近似 token 重叠量（默认 0）")
    p.add_argument("--no-keep-tables", dest="keep_tables", action="store_false",
                   help="允许拆分表格（默认保护表格不被切开）")
    p.add_argument("--no-keep-code", dest="keep_code", action="store_false",
                   help="允许拆分围栏代码块（默认保护代码块不被切开）")
    p.add_argument("--tokenizer", default="heuristic", choices=["heuristic", "jieba"],
                   help="中文分词/断块方式：heuristic（默认，纯标准库启发式）/ jieba（词边界，需已安装 jieba）")
    p.add_argument("--meta", default=None, help="输出统计与覆盖校验 JSON 的路径")
    p.add_argument("--source", default=None, help="写入每个 chunk 的 source 字段（来源路径）")
    p.set_defaults(keep_tables=True, keep_code=True)
    return p


def _die(msg):
    print(f"错误：{msg}", file=sys.stderr)
    return 1


def _write_text(path, content):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def main(argv=None):
    args = build_parser().parse_args(argv)

    try:
        with open(args.input, "r", encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return _die(f"输入文件不存在：{args.input}")
    except IsADirectoryError:
        return _die(f"输入路径是目录，不是 Markdown 文件：{args.input}")
    except UnicodeDecodeError:
        return _die(f"输入文件不是合法的 UTF-8 文本：{args.input}")
    except OSError as exc:
        return _die(f"无法读取输入文件 {args.input}：{exc}")

    try:
        chunks = chunk_markdown(
            text,
            strategy=args.strategy,
            max_chars=args.max_chars,
            max_tokens=args.max_tokens,
            overlap_chars=args.overlap_chars,
            overlap_tokens=args.overlap_tokens,
            keep_tables=args.keep_tables,
            keep_code=args.keep_code,
            tokenizer=args.tokenizer,
        )
    except ValueError as exc:
        return _die(str(exc))

    records = []
    for chunk in chunks:
        row = chunk.to_dict()
        if args.source is not None:
            row["source"] = args.source
        records.append(row)

    jsonl = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records)
    try:
        if args.output:
            _write_text(args.output, jsonl)
        else:
            sys.stdout.write(jsonl)
    except OSError as exc:
        return _die(f"无法写入输出文件：{exc}")

    if args.meta:
        coverage = check_coverage(chunks, len(text))
        total_tokens = sum(c.token_count for c in chunks)
        meta = {
            "input": args.input,
            "source": args.source if args.source is not None else args.input,
            "strategy": args.strategy,
            "chunk_count": len(chunks),
            "total_chars": len(text),
            "total_tokens": total_tokens,
            "avg_tokens": round(total_tokens / len(chunks), 2) if chunks else 0.0,
            "oversize_count": sum(1 for c in chunks if c.oversize),
            "coverage": coverage,
            "coverage_ok": coverage["ok"],
            "coverage_contiguous": coverage["no_gaps"] and coverage["starts_at_zero"]
            and coverage["ends_at_text_length"],
        }
        try:
            _write_text(args.meta, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
        except OSError as exc:
            return _die(f"无法写入统计文件：{exc}")

    if args.output:
        print(f"已输出 {len(chunks)} 个分块 -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
