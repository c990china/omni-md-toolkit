# -*- coding: utf-8 -*-
"""语料近重复检测内核：SimHash（64 位）与 MinHash（128 个哈希函数）。

纯标准库实现，既供 ``scripts/dedupe_md.py`` 调用，也可直接作为库使用：

    >>> from omni_md_toolkit.dedupe import simhash64, similarity
    >>> a = simhash64("一段用于演示的文本内容")
    >>> b = simhash64("一段用于演示的文本内容")
    >>> similarity(a, b)
    1.0

约定：
  * 文本按字符切 shingle（默认 4-gram）；``window`` 为最多参与指纹的 shingle 数，
    超出时按等距采样覆盖全文，保证长文档也有代表性且结果确定。
  * 空文本 / 无法产生 shingle 的文本，SimHash 指纹为 0；MinHash 为全 0 向量。
"""
import hashlib
import re
from collections import Counter

SIMHASH_BITS = 64
MINHASH_NUM_HASHES = 128
# MinHash 使用的梅森素数 2^61 - 1
_MINHASH_PRIME = (1 << 61) - 1


# ---------------------------------------------------------------- 文本预处理 / 噪声剥离

_FENCE_RE = re.compile(r"(?ms)^[ \t]*(```+|~~~+)[^\n]*\n.*?^[ \t]*\1[ \t]*$")
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def normalize_text(text, keep_code=False):
    """去除 HTML 与代码块噪声，折叠空白并转小写。

    ``keep_code=True`` 时保留代码块内容参与指纹（仍会去掉 HTML 标签与注释）。
    """
    if not text:
        return ""
    if text.startswith("\ufeff"):
        text = text[1:]
    if not keep_code:
        text = _FENCE_RE.sub(" ", text)
        text = _INLINE_CODE_RE.sub(" ", text)
    text = _HTML_COMMENT_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    return _WS_RE.sub(" ", text.lower()).strip()


# ---------------------------------------------------------------- shingle 抽取

def _shingles(text, shingle=4, window=64):
    """把文本切成字符 shingle 列表；超过 window 时等距采样。"""
    if not text or shingle <= 0:
        return []
    if len(text) <= shingle:
        feats = [text]
    else:
        feats = [text[i:i + shingle] for i in range(len(text) - shingle + 1)]
    if window and window > 0 and len(feats) > window:
        n = len(feats)
        if window == 1:
            return [feats[0]]
        idx = [(i * (n - 1)) // (window - 1) for i in range(window)]
        feats = [feats[j] for j in idx]
    return feats


# ---------------------------------------------------------------- SimHash

def simhash64(text, shingle=4, window=64):
    """计算文本的 64 位 SimHash 指纹。

    4-gram shingle 的 MD5 前 8 字节作为 64 位哈希；按出现频次加权，
    每一位正负投票，正值取 1，否则取 0。空文本返回 0。
    """
    feats = _shingles(text, shingle=shingle, window=window)
    if not feats:
        return 0
    weights = Counter(feats)
    vec = [0] * SIMHASH_BITS
    for feat, weight in weights.items():
        digest = hashlib.md5(feat.encode("utf-8")).digest()
        h = int.from_bytes(digest[:8], "big")
        for bit in range(SIMHASH_BITS):
            if (h >> bit) & 1:
                vec[bit] += weight
            else:
                vec[bit] -= weight
    fp = 0
    for bit, vote in enumerate(vec):
        if vote > 0:
            fp |= (1 << bit)
    return fp


def hamming(a, b):
    """两个整数指纹之间的汉明距离。"""
    return (int(a) ^ int(b)).bit_count()


# ---------------------------------------------------------------- MinHash

def _minhash_params(num_hashes=MINHASH_NUM_HASHES):
    """由固定种子派生 (a, b) 系数，保证跨进程 / 跨平台结果稳定。"""
    a_list = []
    b_list = []
    for i in range(num_hashes):
        digest = hashlib.md5(f"omni-md-toolkit-minhash-{i}".encode("utf-8")).digest()
        a_list.append((int.from_bytes(digest[:8], "big") % (_MINHASH_PRIME - 1)) + 1)
        b_list.append(int.from_bytes(digest[8:16], "big") % _MINHASH_PRIME)
    return a_list, b_list


def minhash(text, num_hashes=MINHASH_NUM_HASHES, shingle=4, window=64):
    """计算文本的 MinHash 签名（默认 128 维元组）；空文本返回全 0 签名。"""
    if num_hashes <= 0:
        raise ValueError("num_hashes 必须为正整数")
    feats = set(_shingles(text, shingle=shingle, window=window))
    if not feats:
        return tuple(0 for _ in range(num_hashes))
    base_hashes = []
    for feat in feats:
        digest = hashlib.md5(feat.encode("utf-8")).digest()
        base_hashes.append(int.from_bytes(digest[:8], "big") % _MINHASH_PRIME)
    a_list, b_list = _minhash_params(num_hashes)
    sig = []
    for i in range(num_hashes):
        a = a_list[i]
        b = b_list[i]
        sig.append(min((a * x + b) % _MINHASH_PRIME for x in base_hashes))
    return tuple(sig)


# ---------------------------------------------------------------- 相似度 / 聚类

def similarity(a, b):
    """相似度：整数指纹按 SimHash 汉明距离计算，序列按 MinHash 签名重合率计算。"""
    if isinstance(a, int) and isinstance(b, int):
        return 1.0 - hamming(a, b) / float(SIMHASH_BITS)
    if len(a) != len(b):
        raise ValueError("MinHash 签名长度不一致")
    if not a:
        return 1.0
    equal = sum(1 for x, y in zip(a, b) if x == y)
    return equal / float(len(a))


def fingerprint(text, algo="simhash", shingle=4, window=64):
    """按算法名计算指纹（``simhash`` 或 ``minhash``）。"""
    name = (algo or "simhash").lower()
    if name == "simhash":
        return simhash64(text, shingle=shingle, window=window)
    if name == "minhash":
        return minhash(text, shingle=shingle, window=window)
    raise ValueError(f"未知算法：{algo}（可选 simhash / minhash）")


def cluster_fingerprints(fingerprints, threshold=0.92):
    """按相似度阈值贪心聚类。

    返回仅包含「重复成员」的分组列表，每组为
    ``{"rep": 代表下标, "members": [{"index": 成员下标, "similarity": 与代表相似度}]}``。
    代表取组内最先出现的文件（调用方按路径排序后传入即可保证确定性）。
    """
    groups = []
    for idx, fp in enumerate(fingerprints):
        best = None
        for group in groups:
            score = similarity(fingerprints[group["rep"]], fp)
            if score >= threshold and (best is None or score > best[0]):
                best = (score, group)
        if best is not None:
            best[1]["members"].append({"index": idx, "similarity": best[0]})
        else:
            groups.append({"rep": idx, "members": []})
    return [g for g in groups if g["members"]]
