# -*- coding: utf-8 -*-
"""Markdown 语料检索评估 harness（纯标准库）。

对指定语料目录（递归 *.md）运行内置基线检索器，并用 gold JSONL 中的相关文档
计算 hit@k / recall@k / MRR / NDCG@k，给出可复现的量化分数。

用法：
  python scripts/eval_retrieval.py --corpus "docs" --gold gold.jsonl
  python scripts/eval_retrieval.py --corpus "docs" --gold gold.jsonl --retriever lexical --k 5 --json

gold.jsonl 每行一条查询：
  {"query": "...", "relevant": ["相对路径.md", ...]}
  {"query": "...", "relevant_ids": ["相对路径.md", ...]}

内置检索器（--retriever）：
  substring   查询词在文档里的出现次数（大小写不敏感）
  lexical     简单 TF-IDF（英文/数字按词，中文按 2-gram）

退出码：
  0 成功（含 gold 为空、语料为空、查询无命中等可计 0 的边界）
  2 参数或输入错误（语料目录不存在、gold 无法解析等）
"""
import argparse
import json
import math
import os
import re
import sys
from collections import Counter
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
    from omni_md_toolkit import eval_metrics
except ImportError:
    _SRC = Path(__file__).resolve().parent.parent / "src"
    if _SRC.is_dir():
        sys.path.insert(0, str(_SRC))
    from omni_md_toolkit import eval_metrics

TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+")
CJK_RE = re.compile(r"^[\u4e00-\u9fff]+$")


def query_terms(query):
    """substring 检索器的查询词：英文/数字按词，连续中文按整段（先去标点）。"""
    return [t for t in TOKEN_RE.findall(query.lower()) if t]


def lexical_tokens(text):
    """lexical 分词：英文/数字按词，中文按 2-gram（单字中文退化为 1-gram）。"""
    tokens = []
    for run in TOKEN_RE.findall(text.lower()):
        if CJK_RE.match(run):
            if len(run) == 1:
                tokens.append(run)
            else:
                tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
        else:
            tokens.append(run)
    return tokens


def load_corpus(corpus_dir):
    """读取语料目录下所有 .md，返回 {posix 相对路径: 文本}；空目录返回空字典。"""
    root = Path(corpus_dir)
    docs = {}
    for path in sorted(root.rglob("*.md")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        try:
            docs[rel] = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ValueError("读取语料失败：%s（%s）" % (rel, exc))
    return docs


def _normalize_id(value):
    value = value.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value


def load_gold(path):
    """读取 gold JSONL，返回 [{"query": ..., "relevant": [...], "source_key": ...}]。"""
    queries = []
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError("gold 第 %d 行不是合法 JSON：%s" % (lineno, exc))
            if not isinstance(row, dict):
                raise ValueError("gold 第 %d 行必须是 JSON 对象" % lineno)
            query = row.get("query")
            if not isinstance(query, str) or not query.strip():
                raise ValueError("gold 第 %d 行缺少非空字符串字段 query" % lineno)
            if row.get("relevant") is not None:
                raw_ids = row["relevant"]
                source_key = "relevant"
            elif row.get("relevant_ids") is not None:
                raw_ids = row["relevant_ids"]
                source_key = "relevant_ids"
            else:
                raw_ids = []
                source_key = "relevant"
            if not isinstance(raw_ids, list) or not all(isinstance(x, str) for x in raw_ids):
                raise ValueError("gold 第 %d 行 %s 必须是字符串数组" % (lineno, source_key))
            relevant = [_normalize_id(x) for x in raw_ids]
            queries.append({"query": query, "relevant": relevant, "source_key": source_key})
    return queries


def rank_substring(query, docs):
    """按查询词出现总次数降序；同分按 id 字典序，保证可复现。"""
    terms = query_terms(query)
    if not terms:
        return []
    scored = []
    for doc_id, text in docs.items():
        low = text.lower()
        score = sum(low.count(term) for term in terms)
        if score > 0:
            scored.append((doc_id, score))
    scored.sort(key=lambda pair: (-pair[1], pair[0]))
    return [doc_id for doc_id, _ in scored]


def build_lexical_index(docs):
    """构建极简 TF-IDF 索引：返回 (tf_by_doc, idf)。"""
    tf_by_doc = {}
    df = Counter()
    for doc_id, text in docs.items():
        tf = Counter(lexical_tokens(text))
        tf_by_doc[doc_id] = tf
        for token in tf:
            df[token] += 1
    total = len(docs)
    idf = {token: math.log((total + 1.0) / (count + 1.0)) + 1.0 for token, count in df.items()}
    return tf_by_doc, idf


def rank_lexical(query, docs, index=None):
    """TF-IDF 打分降序；同分按 id 字典序。"""
    if index is None:
        index = build_lexical_index(docs)
    tf_by_doc, idf = index
    q_tokens = set(lexical_tokens(query))
    if not q_tokens:
        return []
    scored = []
    for doc_id, tf in tf_by_doc.items():
        score = sum(tf[token] * idf.get(token, 0.0) for token in q_tokens if token in tf)
        if score > 0:
            scored.append((doc_id, score))
    scored.sort(key=lambda pair: (-pair[1], pair[0]))
    return [doc_id for doc_id, _ in scored]


def run_eval(docs, gold_queries, retriever, k):
    """对每条 gold 查询检索并计算指标，返回 (per_query, summary)。"""
    index = build_lexical_index(docs) if retriever == "lexical" else None
    per_query = []
    for item in gold_queries:
        query = item["query"]
        if retriever == "substring":
            ranked = rank_substring(query, docs)
        else:
            ranked = rank_lexical(query, docs, index)
        metrics = eval_metrics.evaluate(item["relevant"], ranked, k)
        missing = [rid for rid in item["relevant"] if rid not in docs]
        entry = {
            "query": query,
            "relevant": item["relevant"],
            "retrieved": ranked[:k],
        }
        if missing:
            entry["missing_relevant"] = missing
        entry.update(metrics)
        per_query.append(entry)

    summary = {}
    for key in eval_metrics.METRIC_KEYS:
        if per_query:
            summary[key] = sum(row[key] for row in per_query) / len(per_query)
        else:
            summary[key] = 0.0
    return per_query, summary


def print_table(retriever, k, docs, per_query, summary):
    print("检索评估  retriever=%s  k=%d  查询数=%d  语料数=%d"
          % (retriever, k, len(per_query), len(docs)))
    if not per_query:
        print("（gold 为空，所有指标计 0）")
    else:
        print("%-40s %8s %10s %8s %8s" % ("query", "hit@k", "recall@k", "mrr", "ndcg@k"))
        print("-" * 80)
        for row in per_query:
            q = row["query"]
            if len(q) > 38:
                q = q[:35] + "..."
            print("%-40s %8.4f %10.4f %8.4f %8.4f"
                  % (q, row["hit@k"], row["recall@k"], row["mrr"], row["ndcg@k"]))
            if row.get("missing_relevant"):
                print("    [提示] 语料中找不到相关路径：%s" % ", ".join(row["missing_relevant"]))
        print("-" * 80)
    print("汇总: hit@k=%.4f  recall@k=%.4f  mrr=%.4f  ndcg@k=%.4f"
          % (summary["hit@k"], summary["recall@k"], summary["mrr"], summary["ndcg@k"]))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Markdown 语料检索评估：hit@k / recall@k / MRR / NDCG@k（纯标准库）")
    ap.add_argument("--corpus", required=True, help="语料目录（递归扫描 *.md）")
    ap.add_argument("--gold", required=True,
                    help="gold JSONL：每行含 query 与 relevant（相对路径）或 relevant_ids")
    ap.add_argument("--retriever", choices=["substring", "lexical"], default="substring",
                    help="内置基线检索器（默认 substring）")
    ap.add_argument("--k", type=int, default=5, help="评估截断位置 k（默认 5）")
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = ap.parse_args(argv)

    if args.k <= 0:
        sys.stderr.write("[错误] --k 必须是正整数\n")
        return 2
    corpus_root = Path(args.corpus)
    if not corpus_root.is_dir():
        sys.stderr.write("[错误] 语料目录不存在：%s\n" % args.corpus)
        return 2
    gold_path = Path(args.gold)
    if not gold_path.is_file():
        sys.stderr.write("[错误] gold 文件不存在：%s\n" % args.gold)
        return 2

    try:
        docs = load_corpus(corpus_root)
        gold_queries = load_gold(gold_path)
    except (ValueError, OSError) as exc:
        sys.stderr.write("[错误] %s\n" % exc)
        return 2

    if not docs:
        sys.stderr.write("[提示] 语料目录中未找到任何 .md：%s\n" % args.corpus)

    per_query, summary = run_eval(docs, gold_queries, args.retriever, args.k)

    if args.json:
        payload = {
            "queries": per_query,
            "summary": summary,
            "retriever": args.retriever,
            "k": args.k,
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    else:
        print_table(args.retriever, args.k, docs, per_query, summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
