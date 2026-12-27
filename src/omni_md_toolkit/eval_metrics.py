# -*- coding: utf-8 -*-
"""检索评估指标（纯函数，仅标准库）。

用于量化评估 Markdown 分块 / 检索结果，输入为单条查询的「金标相关 id 列表」与
「按相关性排序的检索结果 id 列表」。所有函数都容忍：空列表、k 超过结果数、
结果或金标里的重复 id。

指标口径：
  hit@k     前 k 条是否至少命中一个相关 id（命中 1.0，否则 0.0；金标为空记 0.0）
  recall@k  前 k 条覆盖了多少比例的不同相关 id
  mrr       首个命中相关 id 的倒数排名（在全量结果里找）
  ndcg@k    二值相关性 NDCG@k（重复结果按「首次出现有效，重复不再计增益」处理）
"""
import math

METRIC_KEYS = ("hit@k", "recall@k", "mrr", "ndcg@k")


def _unique(items):
    """保序去重；id 均为字符串，可直接哈希。"""
    out = []
    seen = set()
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def hit_at_k(gold, results, k):
    """前 k 条结果是否命中至少一个相关 id。"""
    if k <= 0 or not gold:
        return 0.0
    relevant = set(gold)
    for item in results[:k]:
        if item in relevant:
            return 1.0
    return 0.0


def recall_at_k(gold, results, k):
    """前 k 条结果覆盖的不同相关 id 占全部相关 id 的比例。"""
    if k <= 0:
        return 0.0
    relevant = _unique(gold)
    if not relevant:
        return 0.0
    hit = set()
    for item in results[:k]:
        if item in relevant:
            hit.add(item)
    return len(hit) / len(relevant)


def mrr(gold, results):
    """首个相关结果排名的倒数（从头到尾找，不截断）。"""
    if not gold:
        return 0.0
    relevant = set(gold)
    for rank, item in enumerate(results, 1):
        if item in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(gold, results, k):
    """二值相关性的 NDCG@k；重复结果只在首次出现的位置计增益。"""
    if k <= 0:
        return 0.0
    relevant = _unique(gold)
    if not relevant:
        return 0.0
    dcg = 0.0
    seen = set()
    for rank, item in enumerate(results[:k], 1):
        if item in seen:
            continue
        seen.add(item)
        if item in relevant:
            dcg += 1.0 / math.log2(rank + 1)
    ideal_len = min(k, len(relevant))
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_len + 1))
    return dcg / idcg if idcg > 0 else 0.0


def evaluate(gold, results, k):
    """返回单条查询的四项指标。"""
    return {
        "hit@k": hit_at_k(gold, results, k),
        "recall@k": recall_at_k(gold, results, k),
        "mrr": mrr(gold, results),
        "ndcg@k": ndcg_at_k(gold, results, k),
    }
