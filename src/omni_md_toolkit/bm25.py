# -*- coding: utf-8 -*-
"""内置 BM25 检索内核（纯标准库，无第三方依赖）。

面向 Markdown / 文本语料的关键词相关性打分与排序，可配合 chunk 做 RAG 召回：

* 分词默认 ``cjk-bigram``：英文按 ``\\w+`` 小写切词，中文按字符 bigram 切分
  （无需 jieba，单字中文退化为该单字）；
* 也可切换 ``word``：整段按 ``\\w+`` 小写切词；
* 标准 BM25：IDF 对数平滑、词频饱和（k1）、文档长度归一（b）；
* 索引可 ``to_dict`` / ``from_dict`` 或 ``save`` / ``load`` 做 JSON 持久化 round-trip。
"""
import json
import math
import re
from collections import Counter
from pathlib import Path

__all__ = ["BM25Index", "tokenize", "TOKENIZERS"]

TOKENIZERS = ("cjk-bigram", "word")

_CJK_RANGES = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_CJK_RE = re.compile(f"[{_CJK_RANGES}]")
_WORD_RE = re.compile(r"\w+")
_SCAN_RE = re.compile(f"[{_CJK_RANGES}]+|[^\\W{_CJK_RANGES}]+")

_FORMAT = "omni-md-toolkit-bm25"
_VERSION = 1


def tokenize(text, tokenizer="cjk-bigram"):
    """把文本切成检索 token 列表（小写）。

    * ``word``：``re.findall(r"\\w+", text.lower())``
    * ``cjk-bigram``：中文连续片段切成字符 bigram（单字保留单字），
      其余字母数字下划线片段按整个词小写。
    """
    if tokenizer not in TOKENIZERS:
        raise ValueError(f"未知分词器 {tokenizer!r}，可选：{', '.join(TOKENIZERS)}")
    lower = text.lower()
    if tokenizer == "word":
        return _WORD_RE.findall(lower)
    tokens = []
    for match in _SCAN_RE.finditer(lower):
        seg = match.group(0)
        if _CJK_RE.match(seg):
            if len(seg) == 1:
                tokens.append(seg)
            else:
                tokens.extend(seg[i:i + 2] for i in range(len(seg) - 1))
        else:
            tokens.append(seg)
    return tokens


def _make_snippet(text, query_tokens, tokenizer, max_chars=120):
    """从文档中挑出命中查询 token 最多的一行，截成片段。"""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    qset = set(query_tokens)
    best_line = lines[0]
    best_hits = -1
    for line in lines:
        hits = len(qset & set(tokenize(line, tokenizer))) if qset else 0
        if hits > best_hits:
            best_hits = hits
            best_line = line
            if qset and hits == len(qset):
                break
    if len(best_line) <= max_chars:
        return best_line
    positions = [best_line.lower().find(tok) for tok in qset if best_line.lower().find(tok) >= 0]
    if positions:
        start = max(0, min(positions) - max_chars // 3)
        start = min(start, max(0, len(best_line) - max_chars))
        end = min(len(best_line), start + max_chars)
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(best_line) else ""
        return prefix + best_line[start:end] + suffix
    return best_line[:max_chars - 1] + "…"


class BM25Index:
    """BM25 倒排索引。

    ``docs`` 为文档文本列表，检索结果里的 ``doc_id`` 即其在列表中的下标。
    """

    def __init__(self, docs, k1=1.5, b=0.75, tokenizer="cjk-bigram"):
        if k1 < 0:
            raise ValueError("k1 必须 >= 0")
        if not 0.0 <= b <= 1.0:
            raise ValueError("b 必须在 [0, 1] 区间内")
        if tokenizer not in TOKENIZERS:
            raise ValueError(f"未知分词器 {tokenizer!r}，可选：{', '.join(TOKENIZERS)}")
        self.docs = list(docs)
        for doc in self.docs:
            if not isinstance(doc, str):
                raise TypeError("docs 中的每个元素都必须是 str")
        self.k1 = float(k1)
        self.b = float(b)
        self.tokenizer = tokenizer
        self._build()

    def _build(self):
        n = len(self.docs)
        self.tfs = []
        self.doc_lens = []
        self.postings = {}
        for idx, doc in enumerate(self.docs):
            tokens = tokenize(doc, self.tokenizer)
            self.doc_lens.append(len(tokens))
            counts = Counter(tokens)
            self.tfs.append(dict(counts))
            for term, tf in counts.items():
                self.postings.setdefault(term, []).append((idx, tf))
        self.avgdl = (sum(self.doc_lens) / n) if n else 0.0
        self.df = {term: len(plist) for term, plist in self.postings.items()}
        self.idf = {
            term: math.log(1.0 + (n - df + 0.5) / (df + 0.5))
            for term, df in self.df.items()
        }

    @property
    def num_docs(self):
        return len(self.docs)

    def search(self, query, top_k=10):
        """返回 ``[(doc_id, score, snippet), ...]``，按相关度降序（同分按 doc_id 升序）。"""
        if top_k <= 0 or not query or not str(query).strip() or not self.docs:
            return []
        query = str(query)
        q_tokens = tokenize(query, self.tokenizer)
        if not q_tokens:
            return []
        q_counts = Counter(q_tokens)
        scores = {}
        avgdl = self.avgdl or 1.0
        norm_base = 1.0 - self.b + self.b / avgdl
        for term, q_tf in q_counts.items():
            idf = self.idf.get(term)
            if idf is None:
                continue
            weight = idf * q_tf
            for idx, tf in self.postings.get(term, ()):
                dl = self.doc_lens[idx]
                denom = tf + self.k1 * norm_base * dl
                scores[idx] = scores.get(idx, 0.0) + weight * (tf * (self.k1 + 1.0)) / denom
        if not scores:
            return []
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:top_k]
        return [
            (idx, score, _make_snippet(self.docs[idx], q_tokens, self.tokenizer))
            for idx, score in ranked
        ]

    def to_dict(self):
        return {
            "format": _FORMAT,
            "version": _VERSION,
            "k1": self.k1,
            "b": self.b,
            "tokenizer": self.tokenizer,
            "docs": self.docs,
            "doc_lens": self.doc_lens,
            "avgdl": self.avgdl,
            "df": self.df,
            "idf": self.idf,
            "postings": {
                term: [[idx, tf] for idx, tf in plist]
                for term, plist in self.postings.items()
            },
        }

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("索引数据必须是 JSON 对象")
        if data.get("format") != _FORMAT or data.get("version") != _VERSION:
            raise ValueError("索引文件格式或版本不兼容")
        docs = data.get("docs")
        if not isinstance(docs, list) or not all(isinstance(d, str) for d in docs):
            raise ValueError("索引缺少合法的 docs 列表")
        k1 = data.get("k1", 1.5)
        b = data.get("b", 0.75)
        tokenizer = data.get("tokenizer", "cjk-bigram")
        if tokenizer not in TOKENIZERS:
            raise ValueError(f"未知分词器 {tokenizer!r}")
        idx = cls.__new__(cls)
        idx.docs = list(docs)
        idx.k1 = float(k1)
        idx.b = float(b)
        idx.tokenizer = tokenizer
        try:
            doc_lens = [int(x) for x in data["doc_lens"]]
            avgdl = float(data["avgdl"])
            df = {str(k): int(v) for k, v in data["df"].items()}
            idf = {str(k): float(v) for k, v in data["idf"].items()}
            postings = {
                str(term): [(int(pair[0]), int(pair[1])) for pair in pairs]
                for term, pairs in data["postings"].items()
            }
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"索引数据损坏：{exc}") from exc
        if len(doc_lens) != len(idx.docs):
            raise ValueError("索引数据损坏：doc_lens 与 docs 数量不一致")
        tfs = [dict() for _ in idx.docs]
        for term, pairs in postings.items():
            for doc_idx, tf in pairs:
                if doc_idx < 0 or doc_idx >= len(tfs):
                    raise ValueError("索引数据损坏：postings 中 doc_id 越界")
                tfs[doc_idx][term] = tf
        idx.tfs = tfs
        idx.doc_lens = doc_lens
        idx.avgdl = avgdl
        idx.df = df
        idx.idf = idf
        idx.postings = postings
        return idx

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)
