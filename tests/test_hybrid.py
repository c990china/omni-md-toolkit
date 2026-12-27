# -*- coding: utf-8 -*-
"""混合检索内核 + hybrid 子命令：RRF 手算、多路融合、权重、top、JSON、边界。"""
import json

import pytest
from conftest import load_script

from omni_md_toolkit import hybrid
from omni_md_toolkit.hybrid import (
    Doc,
    HybridError,
    cosine_similarity,
    hybrid_search,
    linear_fuse,
    load_vectors,
    phrase_scores,
    rrf_fuse,
)

cli_script = load_script("hybrid_search")


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return str(path)


def run_cli(capsys, *argv):
    rc = cli_script.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


# ---------------------------------------------------------------- RRF 数值手算

def test_rrf_hand_calculated_values():
    routes = {
        "a": {"d1": 3.0, "d2": 2.0, "d3": 1.0},
        "b": {"d2": 5.0},
    }
    hits = rrf_fuse(routes, k=10)
    scores = {h.id: h.score for h in hits}
    assert scores["d1"] == pytest.approx(1 / 11)
    assert scores["d2"] == pytest.approx(1 / 12 + 1 / 11)
    assert scores["d3"] == pytest.approx(1 / 13)
    assert [h.id for h in hits] == ["d2", "d1", "d3"]
    # 每路 rank 从 1 开始且记录在 sources 里
    assert hits[0].ranks == {"a": 2, "b": 1}
    assert hits[1].ranks == {"a": 1}


def test_rrf_default_k_is_60():
    hits = rrf_fuse({"a": {"d1": 1.0}}, k=hybrid.DEFAULT_RRF_K)
    assert hits[0].score == pytest.approx(1 / 61)


def test_rrf_three_routes_coverage_and_order():
    docs = [
        Doc("d1", "d1.md", "apple apple banana"),
        Doc("d2", "d2.md", "apple pie recipe"),
        Doc("d3", "d3.md", "banana bread"),
    ]
    vectors = {"d1": [1.0, 0.0], "d2": [0.6, 0.8], "d3": [0.0, 1.0]}
    hits = hybrid_search(docs, "apple", vectors=vectors, query_vector=[1.0, 0.0], top=0)
    by_id = {h.id: h for h in hits}
    # d1: lexical 1 + phrase 1 + vector 1；d2: lexical 2 + phrase 2 + vector 2
    assert by_id["d1"].ranks == {"bm25": 1, "phrase": 1, "vector": 1}
    assert by_id["d2"].ranks == {"bm25": 2, "phrase": 2, "vector": 2}
    assert by_id["d1"].score == pytest.approx(3 / 61)
    assert by_id["d2"].score == pytest.approx(3 / 62)
    assert by_id["d1"].path == "d1.md"


# ---------------------------------------------------------------- 两路 / weights

def test_two_route_recall_phrase_and_lexical():
    docs = [
        Doc("a", "a.md", "red green blue"),
        Doc("b", "b.md", "green red"),
        Doc("c", "c.md", "blue only"),
    ]
    # 短语 "green red" 只在 b 出现；词法同时命中 a/b
    assert phrase_scores(docs, "green red") == {"b": 1.0}
    hits = hybrid_search(docs, "green red", method="rrf", top=0)
    by_id = {h.id: h for h in hits}
    assert by_id["b"].ranks == {"bm25": 2, "phrase": 1}
    assert by_id["b"].score == pytest.approx(1 / 62 + 1 / 61)
    assert by_id["a"].ranks == {"bm25": 1}      # 只有词法命中
    assert "c" not in by_id


def test_linear_fuse_weights_hand_calculated():
    routes = {
        "a": {"d1": 10.0, "d2": 5.0},
        "b": {"d2": 4.0, "d1": 2.0},
    }
    hits = linear_fuse(routes, weights=[0.6, 0.4])
    scores = {h.id: h.score for h in hits}
    assert scores["d1"] == pytest.approx(0.6 * 1.0 + 0.4 * 0.5)
    assert scores["d2"] == pytest.approx(0.6 * 0.5 + 0.4 * 1.0)
    assert hits[0].id == "d1"


def test_linear_fuse_weight_count_mismatch_raises():
    routes = {"a": {"d1": 1.0}, "b": {"d1": 1.0}}
    with pytest.raises(HybridError):
        linear_fuse(routes, weights=[1.0])
    with pytest.raises(HybridError):
        linear_fuse(routes, weights=[0.5, 0.3, 0.2])


def test_linear_fuse_negative_weight_raises():
    with pytest.raises(HybridError):
        linear_fuse({"a": {"d1": 1.0}}, weights=[-1.0])


def test_weights_three_routes_with_vector():
    docs = [
        Doc("d1", "d1.md", "alpha beta"),
        Doc("d2", "d2.md", "alpha gamma"),
    ]
    vectors = {"d1": [0.0, 1.0], "d2": [1.0, 0.0]}
    hits = hybrid_search(
        docs, "alpha", method="linear", weights=[0.2, 0.3, 0.5],
        vectors=vectors, query_vector=[1.0, 0.0], top=0)
    by_id = {h.id: h for h in hits}
    assert set(by_id["d1"].ranks) == {"bm25", "phrase"}
    assert set(by_id["d2"].ranks) == {"bm25", "phrase", "vector"}
    # d1 向量正交得 0，仅前两路各满分归一；d2 三路均命中
    assert by_id["d2"].score > by_id["d1"].score
    assert by_id["d1"].score == pytest.approx(0.2 * 1.0 + 0.3 * 1.0)


# ---------------------------------------------------------------- top / snippet

def test_top_limits_results():
    docs = [Doc("d%d" % i, "d%d.md" % i, "common " * i) for i in range(1, 6)]
    hits = hybrid_search(docs, "common", top=3)
    assert len(hits) == 3
    # top=0 表示不限条数
    assert len(hybrid_search(docs, "common", top=0)) == 5


def test_snippet_centers_around_query():
    text = "x" * 100 + " needle " + "y" * 100
    docs = [Doc("d", "d.md", text)]
    hits = hybrid_search(docs, "needle", top=1, snippet_limit=20)
    assert "needle" in hits[0].snippet
    assert len(hits[0].snippet) <= 20


# ---------------------------------------------------------------- 边界与报错

def test_empty_query_and_empty_corpus_raise():
    docs = [Doc("d", "d.md", "hello")]
    with pytest.raises(HybridError):
        hybrid_search(docs, "   ")
    with pytest.raises(HybridError):
        hybrid_search([], "hello")


def test_no_hits_returns_empty_list():
    docs = [Doc("d", "d.md", "hello")]
    assert hybrid_search(docs, "zzz-nope") == []


def test_cosine_similarity_values_and_dim_mismatch():
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0
    with pytest.raises(HybridError):
        cosine_similarity([1.0], [1.0, 2.0])


def test_load_vectors_validates_file(tmp_path):
    empty = write(tmp_path / "empty.jsonl", "\n\n")
    with pytest.raises(HybridError):
        load_vectors(empty)
    no_dim = write(tmp_path / "nodim.jsonl", '{"doc_id": "d1", "vector": []}\n')
    with pytest.raises(HybridError):
        load_vectors(no_dim)
    mismatch = write(tmp_path / "mismatch.jsonl",
                     '{"doc_id": "d1", "vector": [1, 2]}\n{"doc_id": "d2", "vector": [1, 2, 3]}\n')
    with pytest.raises(HybridError):
        load_vectors(mismatch)
    bad_json = write(tmp_path / "bad.jsonl", "not json\n")
    with pytest.raises(HybridError):
        load_vectors(bad_json)
    with pytest.raises(HybridError):
        load_vectors(str(tmp_path / "missing.jsonl"))


def test_query_vector_dimension_mismatch_raises(tmp_path):
    vec = write(tmp_path / "v.jsonl", '{"doc_id": "__query__", "vector": [1, 0]}\n'
                                      '{"doc_id": "a.md", "vector": [1, 0, 0]}\n')
    # 向量文件内维度不一致应在加载阶段报错
    with pytest.raises(HybridError):
        load_vectors(vec)
    docs = [Doc("a.md", "a.md", "hello")]
    with pytest.raises(HybridError):
        hybrid_search(docs, "hello", vectors={"a.md": [1.0, 0.0, 0.0]},
                      query_vector=[1.0, 0.0])


# ---------------------------------------------------------------- CLI 输出形态

@pytest.fixture
def corpus(tmp_path):
    write(tmp_path / "a.md", "alpha beta gamma\n")
    write(tmp_path / "b.md", "alpha alpha delta\n")
    write(tmp_path / "c.md", "gamma only\n")
    return tmp_path


def test_cli_json_structure(corpus, capsys):
    rc, out, err = run_cli(capsys, "--dir", corpus, "alpha", "--json")
    assert rc == 0 and err == ""
    data = json.loads(out)
    assert set(data) == {"hits"}
    assert len(data["hits"]) == 2
    first = data["hits"][0]
    assert set(first) == {"id", "path", "score", "sources"}
    assert first["id"] == first["path"]
    assert first["id"].endswith(("a.md", "b.md"))
    assert "bm25" in first["sources"] and isinstance(first["sources"]["bm25"], int)


def test_cli_vectors_and_json_sources(corpus, capsys):
    lines = [
        json.dumps({"doc_id": "__query__", "vector": [1, 0]}),
        json.dumps({"doc_id": str(corpus / "a.md"), "vector": [1, 0]}),
        json.dumps({"doc_id": str(corpus / "c.md"), "vector": [0, 1]}),
    ]
    vec = write(corpus / "vec.jsonl", "\n".join(lines) + "\n")
    rc, out, err = run_cli(capsys, "--dir", corpus, "alpha", "--vectors", vec,
                           "--json", "--top", "1")
    assert rc == 0 and err == ""
    hits = json.loads(out)["hits"]
    assert len(hits) == 1
    assert hits[0]["sources"]["vector"] == 1


def test_cli_linear_weights_and_mismatch(corpus, capsys):
    rc, out, err = run_cli(capsys, "--dir", corpus, "alpha",
                           "--method", "linear", "--weights", "0.6,0.4", "--json")
    assert rc == 0 and err == ""
    assert len(json.loads(out)["hits"]) == 2
    rc, out, err = run_cli(capsys, "--dir", corpus, "alpha",
                           "--method", "linear", "--weights", "0.5,0.3,0.2")
    assert rc == 1 and out == ""
    assert "权重个数与召回路数不符" in err


def test_cli_empty_query_and_empty_corpus_clean_error(tmp_path, capsys):
    rc, out, err = run_cli(capsys, "--dir", tmp_path, "alpha")
    assert rc == 1 and "语料为空" in err and "Traceback" not in err
    write(tmp_path / "a.md", "alpha\n")
    rc, out, err = run_cli(capsys, "--dir", tmp_path, "")
    assert rc == 1 and "查询为空" in err
    rc, out, err = run_cli(capsys, "--dir", tmp_path, "alpha", "--vectors",
                           write(tmp_path / "empty.jsonl", ""))
    assert rc == 1 and "向量文件为空" in err


def test_cli_snippet_output(corpus, capsys):
    rc, out, err = run_cli(capsys, "--dir", corpus, "beta", "--snippet", "6")
    assert rc == 0
    assert "beta" in out
    rc, out, err = run_cli(capsys, "--dir", corpus, "beta", "--snippet", "--json")
    assert rc == 0
    hits = json.loads(out)["hits"]
    assert hits[0]["snippet"] and "beta" in hits[0]["snippet"]
