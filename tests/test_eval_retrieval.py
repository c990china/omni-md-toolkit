"""检索评估脚本：检索器、边界与 CLI 端到端。"""
import json
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, load_script

EVAL_SCRIPT = REPO_ROOT / "scripts" / "eval_retrieval.py"


@pytest.fixture
def eval_mod():
    return load_script("eval_retrieval")


def run_eval_cli(*args):
    proc = subprocess.run(
        [sys.executable, str(EVAL_SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc


def write_corpus(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "guides").mkdir(parents=True)
    (corpus / "intro.md").write_text(
        "# 检索评估\n\n检索评估用来衡量分块与检索质量。\n", encoding="utf-8")
    (corpus / "guides" / "tfidf.md").write_text(
        "# TF-IDF\n\nTF-IDF ranks documents by term frequency and inverse document frequency.\n",
        encoding="utf-8")
    (corpus / "guides" / "cooking.md").write_text(
        "# Cooking\n\nBoil water and add noodles.\n", encoding="utf-8")
    return corpus


def write_gold(tmp_path, rows):
    gold = tmp_path / "gold.jsonl"
    gold.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                    encoding="utf-8")
    return gold


# ---------------------------------------------------------------- 检索器

def test_substring_ranks_by_occurrence_count(eval_mod):
    docs = {
        "a.md": "alpha alpha alpha",
        "b.md": "alpha",
        "c.md": "beta",
    }
    assert eval_mod.rank_substring("alpha", docs) == ["a.md", "b.md"]
    assert eval_mod.rank_substring("beta", docs) == ["c.md"]
    assert eval_mod.rank_substring("missing", docs) == []


def test_substring_matches_chinese_and_ignores_case(eval_mod):
    docs = {"zh.md": "检索评估是质量门禁。", "en.md": "Hello WORLD"}
    assert eval_mod.rank_substring("检索评估", docs) == ["zh.md"]
    assert eval_mod.rank_substring("world", docs) == ["en.md"]


def test_lexical_tfidf_prefers_specific_document(eval_mod):
    docs = {
        "tfidf.md": "tf-idf term frequency term frequency",
        "other.md": "water noodles term",
        "noise.md": "unrelated text",
    }
    assert eval_mod.rank_lexical("term frequency", docs)[0] == "tfidf.md"
    assert eval_mod.rank_lexical("noodles", docs) == ["other.md"]
    assert eval_mod.rank_lexical("absent", docs) == []


def test_lexical_chinese_uses_bigrams(eval_mod):
    assert eval_mod.lexical_tokens("检索评估") == ["检索", "索评", "评估"]
    assert eval_mod.lexical_tokens("A1 中文") == ["a1", "中文"]
    docs = {
        "eval.md": "检索评估衡量分块质量",
        "other.md": "做饭需要加水",
    }
    assert eval_mod.rank_lexical("检索评估", docs) == ["eval.md"]


# ---------------------------------------------------------------- 边界

def test_empty_gold_file_gives_empty_queries_and_zero_summary(tmp_path, eval_mod):
    corpus = write_corpus(tmp_path)
    gold = tmp_path / "gold.jsonl"
    gold.write_text("", encoding="utf-8")
    proc = run_eval_cli("--corpus", str(corpus), "--gold", str(gold), "--json")
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["queries"] == []
    assert data["summary"] == {"hit@k": 0.0, "recall@k": 0.0, "mrr": 0.0, "ndcg@k": 0.0}


def test_empty_corpus_is_counted_zero_without_crash(tmp_path, eval_mod):
    corpus = tmp_path / "empty_corpus"
    corpus.mkdir()
    gold = write_gold(tmp_path, [{"query": "检索", "relevant": ["intro.md"]}])
    proc = run_eval_cli("--corpus", str(corpus), "--gold", str(gold), "--json")
    assert proc.returncode == 0, proc.stderr
    assert "未找到任何 .md" in proc.stderr
    data = json.loads(proc.stdout)
    assert data["summary"] == {"hit@k": 0.0, "recall@k": 0.0, "mrr": 0.0, "ndcg@k": 0.0}


def test_query_with_no_hits_counts_zero(tmp_path):
    corpus = write_corpus(tmp_path)
    gold = write_gold(tmp_path, [{"query": "不存在的词", "relevant": ["intro.md"]}])
    proc = run_eval_cli("--corpus", str(corpus), "--gold", str(gold), "--json")
    assert proc.returncode == 0, proc.stderr
    row = json.loads(proc.stdout)["queries"][0]
    assert row["retrieved"] == []
    assert row["hit@k"] == 0.0 and row["ndcg@k"] == 0.0 and row["mrr"] == 0.0


def test_missing_relative_path_in_gold_is_reported_and_scores_zero(tmp_path):
    corpus = write_corpus(tmp_path)
    gold = write_gold(tmp_path, [{"query": "检索评估", "relevant": ["nope.md"]}])
    proc = run_eval_cli("--corpus", str(corpus), "--gold", str(gold), "--json")
    assert proc.returncode == 0, proc.stderr
    row = json.loads(proc.stdout)["queries"][0]
    assert row["missing_relevant"] == ["nope.md"]
    assert row["hit@k"] == 0.0
    assert row["recall@k"] == 0.0


def test_invalid_gold_jsonl_reports_clean_error(tmp_path):
    corpus = write_corpus(tmp_path)
    gold = tmp_path / "bad.jsonl"
    gold.write_text("{not json}\n", encoding="utf-8")
    proc = run_eval_cli("--corpus", str(corpus), "--gold", str(gold))
    assert proc.returncode == 2
    assert "gold" in proc.stderr and "Traceback" not in proc.stderr


def test_missing_corpus_dir_reports_clean_error(tmp_path):
    gold = write_gold(tmp_path, [{"query": "x", "relevant": []}])
    proc = run_eval_cli("--corpus", str(tmp_path / "nope"), "--gold", str(gold))
    assert proc.returncode == 2
    assert "语料目录不存在" in proc.stderr and "Traceback" not in proc.stderr


def test_non_positive_k_is_rejected(tmp_path):
    corpus = write_corpus(tmp_path)
    gold = write_gold(tmp_path, [{"query": "x", "relevant": []}])
    proc = run_eval_cli("--corpus", str(corpus), "--gold", str(gold), "--k", "0")
    assert proc.returncode == 2
    assert "--k" in proc.stderr


# ---------------------------------------------------------------- CLI 端到端

def test_cli_json_structure_and_values(tmp_path):
    corpus = write_corpus(tmp_path)
    gold = write_gold(tmp_path, [
        {"query": "检索评估", "relevant": ["intro.md"]},
        {"query": "TF-IDF", "relevant_ids": ["guides/tfidf.md"]},
    ])
    proc = run_eval_cli("--corpus", str(corpus), "--gold", str(gold),
                        "--retriever", "lexical", "--k", "1", "--json")
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert set(data) >= {"queries", "summary"}
    assert len(data["queries"]) == 2
    for row in data["queries"]:
        assert {"query", "relevant", "retrieved", "hit@k", "recall@k", "mrr", "ndcg@k"} <= set(row)
        assert len(row["retrieved"]) <= 1
    assert set(data["summary"]) == {"hit@k", "recall@k", "mrr", "ndcg@k"}
    assert data["summary"]["hit@k"] == 1.0
    assert data["summary"]["recall@k"] == 1.0
    assert data["summary"]["mrr"] == 1.0
    assert data["summary"]["ndcg@k"] == 1.0
    assert data["queries"][1]["relevant"] == ["guides/tfidf.md"]


def test_cli_substring_default_table_output(tmp_path):
    corpus = write_corpus(tmp_path)
    gold = write_gold(tmp_path, [{"query": "TF-IDF", "relevant": ["guides/tfidf.md"]}])
    proc = run_eval_cli("--corpus", str(corpus), "--gold", str(gold))
    assert proc.returncode == 0, proc.stderr
    assert "retriever=substring" in proc.stdout
    assert "TF-IDF" in proc.stdout
    assert "hit@k" in proc.stdout and "ndcg@k" in proc.stdout
    assert "汇总:" in proc.stdout


def test_cli_via_package_entrypoint(tmp_path):
    corpus = write_corpus(tmp_path)
    gold = write_gold(tmp_path, [{"query": "检索评估", "relevant": ["intro.md"]}])
    proc = subprocess.run(
        [sys.executable, "-m", "omni_md_toolkit", "eval",
         "--corpus", str(corpus), "--gold", str(gold), "--k", "5", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["summary"]["hit@k"] == 1.0
