# -*- coding: utf-8 -*-
"""混合检索与多路融合内核（纯标准库）。

多路召回：
  * ``bm25``  —— 词法召回（内置 TF-IDF，轻量、确定性）
  * ``phrase`` —— 大小写不敏感子串 / 精确短语召回
  * ``vector`` —— 可选的外部向量召回（余弦相似度，向量来自 JSONL）

融合：
  * ``rrf``    —— Reciprocal Rank Fusion，``score = Σ 1 / (k + rank)``（``k`` 默认 60）
  * ``linear`` —— 各召回路分数归一化后加权求和（``--weights 0.6,0.4``）
"""
import json
import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

DEFAULT_RRF_K = 60
LEXICAL_SOURCE = "bm25"
PHRASE_SOURCE = "phrase"
VECTOR_SOURCE = "vector"
QUERY_VECTOR_ID = "__query__"

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


class HybridError(ValueError):
    """输入 / 参数错误：由调用方转成干净报错，不输出 traceback。"""


@dataclass
class Doc:
    """一篇待检索文档。"""

    id: str
    path: str
    text: str


@dataclass
class Hit:
    """一条融合后的命中结果。"""

    id: str
    path: str
    score: float
    ranks: Dict[str, int] = field(default_factory=dict)
    snippet: str = ""


def tokenize(text: str) -> List[str]:
    """大小写不敏感分词：英文/数字按整词，中文按单字。"""
    return _TOKEN_RE.findall(text.lower())


# ---------------------------------------------------------------- 词法（TF-IDF）召回

def lexical_scores(docs: Sequence[Doc], query: str) -> Dict[str, float]:
    """内置 TF-IDF 召回分数；同分按文档 id 稳定排序前由调用方处理。"""
    terms = tokenize(query)
    if not docs or not terms:
        return {}
    doc_tokens = [tokenize(doc.text) for doc in docs]
    doc_freq: Dict[str, int] = {}
    for tokens in doc_tokens:
        for term in set(tokens):
            doc_freq[term] = doc_freq.get(term, 0) + 1
    total = len(docs)
    scores: Dict[str, float] = {}
    for doc, tokens in zip(docs, doc_tokens):
        tf: Dict[str, int] = {}
        for tok in tokens:
            tf[tok] = tf.get(tok, 0) + 1
        score = 0.0
        for term in terms:
            count = tf.get(term, 0)
            if count:
                idf = math.log((total + 1) / (doc_freq.get(term, 0) + 1)) + 1.0
                score += count * idf
        if score > 0.0:
            scores[doc.id] = score
    return scores


# ---------------------------------------------------------------- 子串 / 精确短语召回

def phrase_scores(docs: Sequence[Doc], query: str) -> Dict[str, float]:
    """包含完整查询短语的文档按出现次数打分。"""
    needle = query.strip().lower()
    if not needle:
        return {}
    scores: Dict[str, float] = {}
    for doc in docs:
        count = doc.text.lower().count(needle)
        if count > 0:
            scores[doc.id] = float(count)
    return scores


# ---------------------------------------------------------------- 外部向量召回

def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def load_vectors(path: str) -> Dict[str, List[float]]:
    """读取向量 JSONL：每行 ``{doc_id, vector}``；校验空文件、缺维度、维度不一致。"""
    records: Dict[str, List[float]] = {}
    dimension: Optional[int] = None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError as exc:
        raise HybridError("无法读取向量文件：%s（%s）" % (path, exc))
    except UnicodeDecodeError as exc:
        raise HybridError("向量文件不是合法 UTF-8：%s（%s）" % (path, exc))
    seen = 0
    for lineno, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line:
            continue
        seen += 1
        try:
            item = json.loads(line)
        except ValueError as exc:
            raise HybridError("向量文件第 %d 行 JSON 无效：%s" % (lineno, exc))
        if not isinstance(item, dict):
            raise HybridError("向量文件第 %d 行必须是 JSON 对象" % lineno)
        doc_id = item.get("doc_id")
        vector = item.get("vector")
        if not isinstance(doc_id, str) or not doc_id:
            raise HybridError("向量文件第 %d 行缺少 doc_id" % lineno)
        if not isinstance(vector, list) or not vector:
            raise HybridError("向量文件第 %d 行缺少向量维度（vector 为空）" % lineno)
        if not all(_is_number(v) for v in vector):
            raise HybridError("向量文件第 %d 行向量含非数值元素" % lineno)
        if dimension is None:
            dimension = len(vector)
        elif len(vector) != dimension:
            raise HybridError(
                "向量文件第 %d 行维度不一致：期望 %d，实际 %d"
                % (lineno, dimension, len(vector)))
        if doc_id in records:
            raise HybridError("向量文件第 %d 行 doc_id 重复：%s" % (lineno, doc_id))
        records[doc_id] = [float(v) for v in vector]
    if seen == 0:
        raise HybridError("向量文件为空：%s" % path)
    return records


def parse_vector_text(text: str) -> List[float]:
    """解析 ``--query-vector`` 的逗号分隔数值。"""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        raise HybridError("查询向量为空")
    result: List[float] = []
    for part in parts:
        try:
            result.append(float(part))
        except ValueError:
            raise HybridError("查询向量含非数值元素：%s" % part)
    return result


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """余弦相似度；维数不等或零向量返回 0。"""
    if len(a) != len(b) or not a:
        raise HybridError("向量维度不一致：%d vs %d" % (len(a), len(b)))
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def vector_scores(docs: Sequence[Doc], vectors: Dict[str, List[float]],
                  query_vector: Sequence[float]) -> Dict[str, float]:
    """对语料中带向量的文档计算余弦相似度（仅保留正分）。"""
    if not query_vector:
        raise HybridError("查询向量为空")
    expected = None
    scores: Dict[str, float] = {}
    matched = 0
    for doc in docs:
        vec = vectors.get(doc.id)
        if vec is None:
            continue
        if expected is None:
            expected = len(vec)
        elif len(vec) != expected:
            raise HybridError("向量维度不一致：%d vs %d" % (expected, len(vec)))
        if len(query_vector) != len(vec):
            raise HybridError(
                "查询向量维度与文档向量不一致：%d vs %d"
                % (len(query_vector), len(vec)))
        matched += 1
        score = cosine_similarity(query_vector, vec)
        if score > 0.0:
            scores[doc.id] = score
    if matched == 0:
        raise HybridError("向量文件与语料没有匹配的 doc_id")
    return scores


# ---------------------------------------------------------------- 融合

def _rank_map(scores: Dict[str, float]) -> Dict[str, int]:
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return {doc_id: idx for idx, (doc_id, _) in enumerate(ordered, start=1)}


def rrf_fuse(route_scores: Dict[str, Dict[str, float]], k: int = DEFAULT_RRF_K,
             paths: Optional[Dict[str, str]] = None) -> List[Hit]:
    """RRF 融合：每个召回路按分数降序定 rank，累加 ``1 / (k + rank)``。"""
    if k < 0:
        raise HybridError("rrf-k 必须为非负数")
    ranks_by_route = {name: _rank_map(scores) for name, scores in route_scores.items()}
    fused: Dict[str, float] = {}
    doc_ranks: Dict[str, Dict[str, int]] = {}
    for name, ranks in ranks_by_route.items():
        for doc_id, rank in ranks.items():
            fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (k + rank)
            doc_ranks.setdefault(doc_id, {})[name] = rank
    ordered = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))
    paths = paths or {}
    return [Hit(doc_id, paths.get(doc_id, doc_id), score, doc_ranks.get(doc_id, {}),
                "") for doc_id, score in ordered]


def linear_fuse(route_scores: Dict[str, Dict[str, float]],
                weights: Sequence[float],
                paths: Optional[Dict[str, str]] = None) -> List[Hit]:
    """线性融合：每路按该路最高分归一化后加权求和。"""
    names = list(route_scores)
    if len(weights) != len(names):
        raise HybridError(
            "权重个数与召回路数不符：权重 %d 个，召回路 %d 条"
            % (len(weights), len(names)))
    if any(w < 0 for w in weights):
        raise HybridError("权重不能为负数")
    ranks_by_route = {name: _rank_map(route_scores[name]) for name in names}
    fused: Dict[str, float] = {}
    doc_ranks: Dict[str, Dict[str, int]] = {}
    for name, weight in zip(names, weights):
        scores = route_scores[name]
        peak = max(scores.values()) if scores else 0.0
        for doc_id, raw in scores.items():
            norm = raw / peak if peak > 0 else 0.0
            fused[doc_id] = fused.get(doc_id, 0.0) + weight * norm
            doc_ranks.setdefault(doc_id, {})[name] = ranks_by_route[name][doc_id]
    ordered = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))
    paths = paths or {}
    return [Hit(doc_id, paths.get(doc_id, doc_id), score, doc_ranks.get(doc_id, {}),
                "") for doc_id, score in ordered]


def make_snippet(text: str, query: str, limit: int = 120) -> str:
    """截取包含查询（若出现）的居中片段，最长 ``limit`` 字符。"""
    if limit <= 0 or not text:
        return ""
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    lower = clean.lower()
    needle = query.strip().lower()
    pos = lower.find(needle) if needle else -1
    if pos < 0:
        return clean[:limit]
    start = max(0, pos - max(0, (limit - len(needle)) // 2))
    start = min(start, max(0, len(clean) - limit))
    return clean[start:start + limit]


def hybrid_search(docs: Sequence[Doc], query: str, method: str = "rrf",
                  rrf_k: int = DEFAULT_RRF_K,
                  weights: Optional[Sequence[float]] = None,
                  vectors: Optional[Dict[str, List[float]]] = None,
                  query_vector: Optional[Sequence[float]] = None,
                  top: int = 10, snippet_limit: int = 0) -> List[Hit]:
    """执行多路召回 + 融合，返回按分数降序的前 ``top`` 条。"""
    q = (query or "").strip()
    if not q:
        raise HybridError("查询为空")
    if not docs:
        raise HybridError("语料为空")
    if top < 0:
        raise HybridError("top 必须为非负数")
    if method not in ("rrf", "linear"):
        raise HybridError("未知融合方式：%s（可选 rrf / linear）" % method)

    route_scores: Dict[str, Dict[str, float]] = {
        LEXICAL_SOURCE: lexical_scores(docs, q),
        PHRASE_SOURCE: phrase_scores(docs, q),
    }
    if vectors is not None:
        if query_vector is None:
            raise HybridError("启用向量召回时必须提供查询向量")
        route_scores[VECTOR_SOURCE] = vector_scores(docs, vectors, query_vector)

    paths = {doc.id: doc.path for doc in docs}
    texts = {doc.id: doc.text for doc in docs}
    if method == "rrf":
        hits = rrf_fuse(route_scores, k=rrf_k, paths=paths)
    else:
        if weights is None:
            weights = [1.0 / len(route_scores)] * len(route_scores) if route_scores else []
        hits = linear_fuse(route_scores, weights, paths=paths)

    if top:
        hits = hits[:top]
    if snippet_limit > 0:
        for hit in hits:
            hit.snippet = make_snippet(texts.get(hit.id, ""), q, snippet_limit)
    return hits


def hit_to_dict(hit: Hit, include_snippet: bool = False) -> Dict[str, object]:
    """序列化为 JSON 输出结构 ``{id, path, score, sources}``。"""
    data: Dict[str, object] = {
        "id": hit.id,
        "path": hit.path,
        "score": hit.score,
        "sources": dict(hit.ranks),
    }
    if include_snippet:
        data["snippet"] = hit.snippet
    return data


def parse_weights(text: str) -> List[float]:
    """解析 ``--weights 0.6,0.4``。"""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        raise HybridError("weights 为空")
    result: List[float] = []
    for part in parts:
        try:
            result.append(float(part))
        except ValueError:
            raise HybridError("权重含非数值元素：%s" % part)
    return result


def route_names(include_vectors: bool) -> Tuple[str, ...]:
    """当前激活的召回路顺序（linear 权重按此顺序对应）。"""
    names = [LEXICAL_SOURCE, PHRASE_SOURCE]
    if include_vectors:
        names.append(VECTOR_SOURCE)
    return tuple(names)
