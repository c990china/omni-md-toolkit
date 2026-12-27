# -*- coding: utf-8 -*-
"""混合检索：词法 + 短语 + 可选向量召回，RRF / 加权线性融合（纯标准库）。

用法：
  python scripts/hybrid_search.py --dir "语料目录" --recursive "关键词"
  python scripts/hybrid_search.py --dir "语料目录" -r "关键词" --method linear --weights 0.6,0.4
  python scripts/hybrid_search.py a.md b.md --query "关键词" --top 5 --json
  python scripts/hybrid_search.py --dir "语料目录" -r "关键词" --vectors vec.jsonl --query-vector "0.1,0.2,0.3"

向量文件为 JSONL，每行 ``{"doc_id": "...", "vector": [...]}``；查询向量用
``--query-vector`` 传入，或在向量文件里放一行 ``{"doc_id": "__query__", "vector": [...]}``。

退出码：0 正常（含无命中）；1 参数 / 输入错误（中文报错，不直出 traceback）。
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
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.abspath(os.path.join(HERE, "..", "src"))
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)
from omni_md_toolkit.hybrid import (  # noqa: E402
    DEFAULT_RRF_K,
    QUERY_VECTOR_ID,
    Doc,
    HybridError,
    hit_to_dict,
    hybrid_search,
    load_vectors,
    parse_vector_text,
    parse_weights,
    route_names,
)

DEFAULT_MAX_FILE = 5 * 1024 * 1024
BINARY_PROBE = 8192


def iter_targets(files, directory, recursive):
    if directory:
        if not os.path.isdir(directory):
            raise HybridError("目录不存在：%s" % directory)
        result = []
        if recursive:
            for root, dirs, names in os.walk(directory):
                dirs.sort()
                for name in sorted(names):
                    if name.lower().endswith(".md"):
                        result.append(os.path.join(root, name))
        else:
            for name in sorted(os.listdir(directory)):
                full = os.path.join(directory, name)
                if os.path.isfile(full) and name.lower().endswith(".md"):
                    result.append(full)
        return result
    result = []
    for path in files:
        if not os.path.isfile(path):
            raise HybridError("文件不存在：%s" % path)
        result.append(path)
    return result


def load_docs(paths, max_file):
    docs = []
    for path in paths:
        try:
            size = os.path.getsize(path)
        except OSError as exc:
            raise HybridError("读取失败：%s（%s）" % (path, exc))
        if size > max_file:
            continue
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError as exc:
            raise HybridError("读取失败：%s（%s）" % (path, exc))
        if b"\x00" in raw[:BINARY_PROBE]:
            continue
        text = raw.decode("utf-8", errors="replace")
        docs.append(Doc(id=path, path=path, text=text))
    return docs


def build_parser():
    parser = argparse.ArgumentParser(
        prog="hybrid",
        description="混合检索：词法 + 短语 + 可选向量召回，RRF / 加权线性融合（纯标准库）。",
    )
    parser.add_argument("paths", nargs="*", help="待检索的 Markdown 文件列表")
    parser.add_argument("--dir", help="待检索目录（扫描 .md 文件）")
    parser.add_argument("-r", "--recursive", action="store_true", help="递归子目录")
    parser.add_argument("-q", "--query", help="检索查询（也可放在末尾位置参数）")
    parser.add_argument("--vectors", help="外部向量 JSONL 文件（{doc_id, vector}）")
    parser.add_argument("--query-vector", help="查询向量，逗号分隔数值")
    parser.add_argument("--method", choices=["rrf", "linear"], default="rrf",
                        help="融合方式：rrf（默认）/ linear")
    parser.add_argument("--rrf-k", type=int, default=DEFAULT_RRF_K,
                        help="RRF 常数 k（默认 60）")
    parser.add_argument("--weights", help="linear 权重，逗号分隔（如 0.6,0.4）")
    parser.add_argument("--top", type=int, default=10, help="返回前 N 条（默认 10）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--snippet", type=int, nargs="?", const=120, default=0,
                        help="截取命中片段，可选长度（默认 120 字符）")
    parser.add_argument("--max-file", type=int, default=DEFAULT_MAX_FILE,
                        help="跳过超过该字节数的文件（默认 5MB）")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    query = args.query
    if query is None and args.paths:
        query = args.paths.pop()
    try:
        if not query or not query.strip():
            raise HybridError("查询为空")
        if not args.dir and not args.paths:
            raise HybridError("请用 --dir 指定目录或在命令行给出文件列表。")

        targets = iter_targets(args.paths, args.dir, args.recursive)
        docs = load_docs(targets, args.max_file)
        if not docs:
            raise HybridError("语料为空（没有可检索的 Markdown 文档）")

        vectors = None
        query_vector = None
        if args.vectors:
            vectors = load_vectors(args.vectors)
            if args.query_vector:
                query_vector = parse_vector_text(args.query_vector)
            elif QUERY_VECTOR_ID in vectors:
                query_vector = vectors.pop(QUERY_VECTOR_ID)
            else:
                raise HybridError(
                    "启用 --vectors 时必须提供 --query-vector，或向量文件内含 %s 记录"
                    % QUERY_VECTOR_ID)

        weights = None
        if args.weights is not None:
            weights = parse_weights(args.weights)
            active = len(route_names(args.vectors is not None))
            if len(weights) != active:
                raise HybridError(
                    "权重个数与召回路数不符：权重 %d 个，召回路 %d 条（%s）"
                    % (len(weights), active, "+".join(route_names(args.vectors is not None))))

        hits = hybrid_search(
            docs, query, method=args.method, rrf_k=args.rrf_k, weights=weights,
            vectors=vectors, query_vector=query_vector, top=args.top,
            snippet_limit=args.snippet or 0)
    except HybridError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 1

    if args.json:
        data = {"hits": [hit_to_dict(h, include_snippet=args.snippet > 0) for h in hits]}
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif not hits:
        print("未找到：%s" % query)
    else:
        for hit in hits:
            line = "%.6f  %s  %s" % (hit.score, hit.id, hit.path)
            if args.snippet > 0 and hit.snippet:
                line += "  " + hit.snippet
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
