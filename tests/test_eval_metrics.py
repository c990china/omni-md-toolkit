"""检索评估指标的数值（手算样例）与边界。"""
import math

import pytest

from omni_md_toolkit import eval_metrics


def test_hit_and_recall_hand_computed():
    gold = ["a", "b", "c"]
    results = ["x", "a", "b"]
    assert eval_metrics.hit_at_k(gold, results, 1) == 0.0
    assert eval_metrics.hit_at_k(gold, results, 2) == 1.0
    assert eval_metrics.recall_at_k(gold, results, 1) == 0.0
    assert eval_metrics.recall_at_k(gold, results, 2) == pytest.approx(1 / 3)
    assert eval_metrics.recall_at_k(gold, results, 3) == pytest.approx(2 / 3)
    assert eval_metrics.recall_at_k(gold, results, 100) == pytest.approx(2 / 3)


def test_mrr_hand_computed():
    assert eval_metrics.mrr(["a"], ["a", "b"]) == 1.0
    assert eval_metrics.mrr(["a"], ["x", "a"]) == pytest.approx(0.5)
    assert eval_metrics.mrr(["a"], ["x", "y", "z", "a"]) == pytest.approx(0.25)
    assert eval_metrics.mrr(["a"], ["x", "y"]) == 0.0
    assert eval_metrics.mrr(["a"], []) == 0.0


def test_ndcg_hand_computed():
    gold = ["a", "b"]
    dcg = 1.0 + 1.0 / math.log2(4)                 # 排名 1 与 3 命中
    idcg = 1.0 + 1.0 / math.log2(3)
    got = eval_metrics.ndcg_at_k(gold, ["a", "x", "b"], 3)
    assert got == pytest.approx(dcg / idcg)
    assert got == pytest.approx(0.9197215, abs=1e-6)
    assert eval_metrics.ndcg_at_k(gold, ["a", "b"], 2) == 1.0
    assert eval_metrics.ndcg_at_k(gold, ["b", "a"], 2) == pytest.approx(
        (1.0 / math.log2(2) + 1.0 / math.log2(3)) / idcg)
    assert eval_metrics.ndcg_at_k(gold, ["x", "y"], 2) == 0.0


def test_ndcg_duplicate_result_does_not_double_gain():
    gold = ["a", "b"]
    results = ["a", "a", "b"]
    dcg = 1.0 + 1.0 / math.log2(4)                 # 第二个 "a" 不重复计增益
    idcg = 1.0 + 1.0 / math.log2(3)
    assert eval_metrics.ndcg_at_k(gold, results, 3) == pytest.approx(dcg / idcg)
    assert eval_metrics.hit_at_k(gold, ["a", "a"], 2) == 1.0
    assert eval_metrics.recall_at_k(gold, ["a", "a"], 2) == pytest.approx(0.5)


def test_duplicate_gold_ids_do_not_inflate_recall():
    assert eval_metrics.recall_at_k(["a", "a"], ["a"], 5) == 1.0
    assert eval_metrics.ndcg_at_k(["a", "a"], ["a"], 5) == 1.0


@pytest.mark.parametrize("k", [0, -1])
def test_non_positive_k_yields_zero(k):
    assert eval_metrics.hit_at_k(["a"], ["a"], k) == 0.0
    assert eval_metrics.recall_at_k(["a"], ["a"], k) == 0.0
    assert eval_metrics.ndcg_at_k(["a"], ["a"], k) == 0.0


def test_empty_inputs_yield_zero():
    assert eval_metrics.hit_at_k([], ["a"], 5) == 0.0
    assert eval_metrics.recall_at_k([], ["a"], 5) == 0.0
    assert eval_metrics.mrr([], ["a"]) == 0.0
    assert eval_metrics.ndcg_at_k([], ["a"], 5) == 0.0
    for key in eval_metrics.METRIC_KEYS:
        assert eval_metrics.evaluate([], [], 5)[key] == 0.0
        assert eval_metrics.evaluate(["a"], [], 5)[key] == 0.0


def test_k_larger_than_results_is_fine():
    gold = ["a"]
    results = ["a"]
    assert eval_metrics.hit_at_k(gold, results, 100) == 1.0
    assert eval_metrics.recall_at_k(gold, results, 100) == 1.0
    assert eval_metrics.ndcg_at_k(gold, results, 100) == 1.0


def test_evaluate_returns_all_keys_and_matches_individual_functions():
    gold = ["a", "c"]
    results = ["b", "c", "a"]
    got = eval_metrics.evaluate(gold, results, 2)
    assert set(got) == set(eval_metrics.METRIC_KEYS)
    assert got["hit@k"] == eval_metrics.hit_at_k(gold, results, 2)
    assert got["recall@k"] == eval_metrics.recall_at_k(gold, results, 2)
    assert got["mrr"] == eval_metrics.mrr(gold, results)
    assert got["ndcg@k"] == eval_metrics.ndcg_at_k(gold, results, 2)
    assert got["hit@k"] == 1.0
    assert got["recall@k"] == pytest.approx(0.5)
    assert got["mrr"] == pytest.approx(0.5)
