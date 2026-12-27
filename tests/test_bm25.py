# -*- coding: utf-8 -*-
"""内置 BM25 检索内核与命令行脚本的离线测试。"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from omni_md_toolkit.bm25 import BM25Index, tokenize

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "bm25_search.py"


def run_script(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def test_ranking_relevant_before_irrelevant():
    docs = [
        "Python packaging with hatchling and wheel metadata.",
        "Bananas and apples are healthy fruit snacks.",
        "BM25 ranks documents by keyword relevance using term frequency.",
        "The weather today is sunny with a light breeze.",
    ]
    index = BM25Index(docs)
    hits = index.search("BM25 keyword relevance", top_k=10)
    assert hits
    assert hits[0][0] == 2
    assert hits[0][1] > 0
    assert hits[0][2].startswith("BM25 ranks documents")
    # 不相关文档不应被召回/排在前面
    returned_ids = [doc_id for doc_id, _, _ in hits]
    assert 1 not in returned_ids and 3 not in returned_ids
    scores = [score for _, score, _ in hits]
    assert scores == sorted(scores, reverse=True)


def test_multiple_queries_pick_different_top_docs():
    docs = [
        "Install the toolkit with pip install omni-md-toolkit.",
        "Chinese tokenization uses character bigrams for retrieval.",
        "Convert docx and pptx files into clean Markdown tables.",
    ]
    index = BM25Index(docs)
    assert index.search("pip install")[0][0] == 0
    assert index.search("bigrams retrieval")[0][0] == 1
    assert index.search("markdown tables")[0][0] == 2


def test_chinese_bigram_search_hits_chinese_doc():
    docs = [
        "这是一份关于季度财务预算的报告。",
        "本文介绍如何用 BM25 做中文检索。",
        "今天天气晴朗，适合去公园散步。",
    ]
    index = BM25Index(docs)
    hits = index.search("中文检索", top_k=5)
    assert hits and hits[0][0] == 1
    assert hits[0][1] > 0
    assert "中文检索" in hits[0][2]
    assert "检索" in tokenize("中文检索", "cjk-bigram")


def test_english_retrieval_and_word_tokenizer():
    docs = [
        "Hatchling builds Python wheels.",
        "Pandas handles tabular data frames.",
    ]
    assert tokenize("Hello, World!", "word") == ["hello", "world"]
    assert tokenize("Hello, World!", "cjk-bigram") == ["hello", "world"]

    index = BM25Index(docs, tokenizer="word")
    hits = index.search("tabular frames")
    assert hits and hits[0][0] == 1


def test_length_normalization_prefers_concise_doc():
    long_doc = "alpha " * 200 + "needle target"
    short_doc = "needle target"
    index = BM25Index([long_doc, short_doc])
    hits = index.search("needle target")
    assert hits[0][0] == 1
    assert hits[0][1] > hits[1][1]


def test_empty_query_no_hits_and_empty_corpus():
    index = BM25Index(["alpha beta", "gamma delta"])
    assert index.search("") == []
    assert index.search("   ") == []
    assert index.search("alpha", top_k=0) == []
    assert index.search("no_such_term_anywhere") == []

    empty = BM25Index([])
    assert empty.search("alpha") == []
    assert empty.avgdl == 0.0


def test_invalid_parameters_raise():
    with pytest.raises(ValueError):
        BM25Index(["a"], tokenizer="unknown")
    with pytest.raises(ValueError):
        BM25Index(["a"], k1=-1)
    with pytest.raises(ValueError):
        BM25Index(["a"], b=1.5)
    with pytest.raises(ValueError):
        tokenize("abc", "unknown")


def test_index_persistence_round_trip(tmp_path):
    docs = [
        "BM25 ranking with term frequency saturation.",
        "中文分块与检索示例。",
    ]
    index = BM25Index(docs, k1=1.2, b=0.6, tokenizer="cjk-bigram")
    expected = index.search("BM25 ranking")
    expected_cn = index.search("中文检索")

    restored = BM25Index.from_dict(index.to_dict())
    assert restored.search("BM25 ranking") == expected
    assert restored.search("中文检索") == expected_cn
    assert restored.k1 == 1.2 and restored.b == 0.6

    path = tmp_path / "idx.json"
    index.save(path)
    loaded = BM25Index.load(path)
    assert loaded.search("BM25 ranking") == expected
    assert loaded.docs == docs


def test_script_directory_search_json(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.md").write_text("# Alpha\n\nBM25 ranking works.\n", encoding="utf-8")
    (tmp_path / "sub" / "b.md").write_text("# 中文\n\n中文检索示例。\n", encoding="utf-8")
    (tmp_path / "ignore.txt").write_text("BM25 ignore me\n", encoding="utf-8")

    proc = run_script("--dir", str(tmp_path), "--query", "BM25 ranking", "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["count"] == 1
    hit = payload["results"][0]
    assert hit["file"] == "a.md"
    assert hit["line"] == 3
    assert hit["rank"] == 1
    assert hit["score"] > 0


def test_script_index_save_and_load_round_trip(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("BM25 persistence round trip.\n\nSecond line about ranking.\n", encoding="utf-8")
    index_file = tmp_path / "idx.json"

    first = run_script(str(doc), "--query", "persistence ranking", "--index", str(index_file), "--json")
    assert first.returncode == 0, first.stderr
    assert index_file.is_file()

    loaded = run_script("--load", str(index_file), "--query", "persistence ranking", "--json")
    assert loaded.returncode == 0, loaded.stderr
    assert json.loads(loaded.stdout)["results"] == json.loads(first.stdout)["results"]

    text_out = run_script("--load", str(index_file), "--query", "persistence ranking")
    assert text_out.returncode == 0
    assert "file:line" in text_out.stdout
    assert "doc.md:" in text_out.stdout


def test_script_empty_query_no_hits_and_empty_dir(tmp_path):
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    proc = run_script("--dir", str(empty_dir), "--query", "anything")
    assert proc.returncode == 0
    assert "语料为空" in proc.stdout

    proc = run_script("--dir", str(empty_dir), "--query", "", "--json")
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["count"] == 0 and payload["results"] == []

    doc = tmp_path / "doc.md"
    doc.write_text("alpha beta\n", encoding="utf-8")
    proc = run_script(str(doc), "--query", "zzz", "--json")
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["count"] == 0 and payload["results"] == []

    proc = run_script("--dir", str(tmp_path / "missing"), "--query", "alpha")
    assert proc.returncode == 2


def test_cli_subcommand_dispatches_to_bm25(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("BM25 via cli entry.\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "omni_md_toolkit", "bm25", str(doc), "--query", "cli entry", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["results"][0]["file"] == "doc.md"
