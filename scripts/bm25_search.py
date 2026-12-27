#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""内置 BM25 相关性检索（纯标准库，无第三方依赖）。

对 Markdown 语料建倒排索引并做关键词打分排序，输出 ``rank  score  file:line  snippet``，
可配合 chunk 做 RAG 召回。

用法：
  python scripts/bm25_search.py --dir "docs" --query "检索 关键词" --top 5
  python scripts/bm25_search.py "a.md" --query "BM25 ranking" --json
  python scripts/bm25_search.py --dir "docs" --index idx.json
  python scripts/bm25_search.py --load idx.json --query "中文检索"
  python scripts/bm25_search.py --dir "docs" --query "BM25" --tokenizer word

退出码：0 成功（含空查询/无命中/空目录）；2 参数或输入错误。
"""
import argparse
import json
import sys
from pathlib import Path

try:
    from omni_md_toolkit.bm25 import BM25Index, tokenize
except ImportError:  # 未安装本包时，直接从源码仓库的 src/ 加载
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from omni_md_toolkit.bm25 import BM25Index, tokenize

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

INDEX_FORMAT = "omni-md-toolkit-bm25-search"
INDEX_VERSION = 1
MD_EXTS = {".md", ".markdown"}


def collect_inputs(input_path=None, dir_path=None):
    """收集待索引文件，返回 ``[(display_name, Path), ...]``（目录递归、字典序）。"""
    if dir_path is not None:
        root = Path(dir_path)
        if not root.exists():
            raise FileNotFoundError(f"目录不存在：{root}")
        if not root.is_dir():
            raise NotADirectoryError(f"不是目录：{root}")
        files = sorted(
            p for p in root.rglob("*")
            if p.is_file() and p.suffix.lower() in MD_EXTS
        )
        return [(p.relative_to(root).as_posix(), p) for p in files]
    if input_path is not None:
        p = Path(input_path)
        if not p.exists():
            raise FileNotFoundError(f"文件不存在：{p}")
        if not p.is_file():
            raise ValueError(f"不是文件：{p}")
        return [(p.name, p)]
    return []


def build_index(pairs, tokenizer, k1, b):
    texts = [path.read_text(encoding="utf-8", errors="replace") for _, path in pairs]
    return BM25Index(texts, k1=k1, b=b, tokenizer=tokenizer)


def save_index(path, index, files):
    payload = {
        "format": INDEX_FORMAT,
        "version": INDEX_VERSION,
        "files": list(files),
        "index": index.to_dict(),
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def load_index(path):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("索引文件格式不兼容")
    if payload.get("format") != INDEX_FORMAT or payload.get("version") != INDEX_VERSION:
        raise ValueError("索引文件格式或版本不兼容")
    files = payload.get("files")
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        raise ValueError("索引文件缺少合法的 files 列表")
    index = BM25Index.from_dict(payload.get("index"))
    if len(files) != index.num_docs:
        raise ValueError("索引文件损坏：files 与文档数量不一致")
    return index, files


def locate_line(text, query_tokens, tokenizer):
    """返回命中查询 token 最多的行号（1-based）及其文本片段。"""
    if not query_tokens:
        return 1, ""
    qset = set(query_tokens)
    best_no = 1
    best_line = ""
    best_hits = 0
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        hits = len(qset & set(tokenize(stripped, tokenizer)))
        if hits > best_hits:
            best_hits = hits
            best_no = line_no
            best_line = stripped
            if hits == len(qset):
                break
    if best_hits == 0:
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped:
                return line_no, stripped[:120]
        return 1, ""
    return best_no, best_line[:160]


def run_search(index, files, query, top_k):
    tokens = tokenize(query, index.tokenizer)
    hits = index.search(query, top_k=top_k)
    results = []
    for rank, (doc_id, score, snippet) in enumerate(hits, start=1):
        text = index.docs[doc_id] if 0 <= doc_id < len(index.docs) else ""
        line_no, line_snippet = locate_line(text, tokens, index.tokenizer)
        results.append({
            "rank": rank,
            "score": round(float(score), 6),
            "doc_id": doc_id,
            "file": files[doc_id] if doc_id < len(files) else str(doc_id),
            "line": line_no,
            "snippet": snippet or line_snippet,
        })
    return results


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="内置 BM25 检索：对 Markdown 语料做关键词相关性打分排序（纯标准库）。",
    )
    ap.add_argument("input", nargs="?", help="单个文件路径（也可用 --dir 指定目录）。")
    ap.add_argument("--dir", dest="dir_path", default=None, help="输入目录（递归扫描 .md / .markdown）。")
    ap.add_argument("--query", default=None, help="查询语句（空字符串视为空查询，干净返回 0 条结果）。")
    ap.add_argument("--top", type=int, default=10, help="返回条数上限（默认 10）。")
    ap.add_argument("--json", action="store_true", help="输出结构化 JSON。")
    ap.add_argument(
        "--tokenizer", choices=("cjk-bigram", "word"), default="cjk-bigram",
        help="分词器：cjk-bigram（中文 bigram + 英文词，默认）或 word（\\w+）。",
    )
    ap.add_argument("--k1", type=float, default=1.5, help="BM25 词频饱和参数 k1（默认 1.5）。")
    ap.add_argument("--b", type=float, default=0.75, help="BM25 长度归一参数 b（默认 0.75）。")
    ap.add_argument("--index", default=None, help="把建好的索引持久化到 JSON 文件。")
    ap.add_argument("--load", default=None, help="从 JSON 索引文件加载，跳过重建。")
    return ap.parse_args(argv)


def emit(args, payload, results):
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if not results:
        print(payload.get("message", "无命中"))
        return
    print("rank  score   file:line  snippet")
    for item in results:
        location = f"{item['file']}:{item['line']}"
        print(f"{item['rank']:<4}  {item['score']:<7.4f}  {location}  {item['snippet']}")


def main(argv=None):
    args = parse_args(argv)
    if args.top <= 0:
        print("Error: --top 必须是正整数。", file=sys.stderr)
        return 2
    if args.query is None:
        print("Error: 缺少 --query。", file=sys.stderr)
        return 2

    try:
        if args.load is not None:
            index, files = load_index(args.load)
        else:
            pairs = collect_inputs(args.input, args.dir_path)
            if not pairs:
                if args.input is None and args.dir_path is None:
                    print("Error: 需要提供输入文件或 --dir 目录。", file=sys.stderr)
                    return 2
                files = []
                index = BM25Index([], k1=args.k1, b=args.b, tokenizer=args.tokenizer)
            else:
                files = [display for display, _ in pairs]
                index = build_index(pairs, args.tokenizer, args.k1, args.b)
            if args.index is not None:
                save_index(args.index, index, files)
    except (OSError, ValueError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    query = args.query
    if not query.strip():
        payload = {
            "query": query,
            "tokenizer": index.tokenizer,
            "top_k": args.top,
            "count": 0,
            "results": [],
            "message": "空查询：未执行检索。",
        }
        emit(args, payload, [])
        return 0
    if index.num_docs == 0:
        payload = {
            "query": query,
            "tokenizer": index.tokenizer,
            "top_k": args.top,
            "count": 0,
            "results": [],
            "message": "语料为空：未找到可检索的文档。",
        }
        emit(args, payload, [])
        return 0

    results = run_search(index, files, query, args.top)
    payload = {
        "query": query,
        "tokenizer": index.tokenizer,
        "top_k": args.top,
        "count": len(results),
        "results": results,
        "message": "" if results else "无命中：没有文档包含查询词。",
    }
    emit(args, payload, results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
