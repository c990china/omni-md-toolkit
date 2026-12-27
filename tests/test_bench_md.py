"""bench_md 纯函数测试：统计中位数/p90、报告渲染、基线比较、合成语料与 HTML 转换。"""
import pytest
from conftest import load_script


def _mod():
    return load_script("bench_md")


def test_percentile_and_median_p90():
    mod = _mod()
    assert mod.percentile([10], 90) == 10.0
    assert mod.percentile([1, 2, 3, 4, 10], 50) == 3.0
    assert mod.percentile([1, 2, 3, 4, 10], 90) == pytest.approx(7.6)
    res = mod.summarize([9.0, 10.0, 11.0], bytes_processed=2 * 1024 * 1024, peak_kb=123.45)
    assert res["median_ms"] == 10.0
    assert res["p90_ms"] == pytest.approx(10.8)
    assert res["mb_per_s"] == pytest.approx(200.0)
    assert res["peak_kb"] == 123.5
    assert set(res) == {"median_ms", "p90_ms", "mb_per_s", "peak_kb"}


def test_summarize_empty_or_zero_bytes():
    mod = _mod()
    with pytest.raises(ValueError):
        mod.percentile([], 90)
    with pytest.raises(ValueError):
        mod.summarize([])
    res = mod.summarize([5.0, 5.0], bytes_processed=0)
    assert res["mb_per_s"] == 0.0
    assert mod.rate_per_sec(40, 2000.0) == 20.0
    assert mod.rate_per_sec(0, 2000.0) == 0.0


def test_compare_baseline_threshold_and_regressions():
    mod = _mod()
    current = {
        "convert": {"median_ms": 125.0},          # +25% > 20% -> 退化
        "chunk": {"median_ms": 105.0},            # +5% -> 正常
        "search": {"skipped": True, "reason": "x"},
        "lint": {"median_ms": 10.0},              # 基线无此项 -> 忽略
        "new": {"median_ms": 50.0},
    }
    baseline = {"bench": {
        "convert": {"median_ms": 100.0},
        "chunk": {"median_ms": 100.0},
        "search": {"median_ms": 1.0},
        "lint": {"median_ms": 0.0},               # 无效基线 -> 忽略
    }}
    cmp = mod.compare_baseline(current, baseline, threshold_pct=20.0)
    assert not cmp["ok"]
    assert [r["name"] for r in cmp["regressions"]] == ["convert"]
    assert cmp["regressions"][0]["delta_pct"] == 25.0
    names = [r["name"] for r in cmp["rows"]]
    assert names == ["chunk", "convert"]
    assert cmp["rows"][0]["regressed"] is False

    # 直接传 bench 字典（无外层 bench）也要兼容
    cmp2 = mod.compare_baseline(current, baseline["bench"], threshold_pct=30.0)
    assert cmp2["ok"]
    assert cmp2["regressions"] == []
    with pytest.raises(ValueError):
        mod.compare_baseline(current, [1, 2, 3])


def test_format_comparison_and_render_report():
    mod = _mod()
    results = {
        "convert": {
            "median_ms": 12.5, "p90_ms": 13.0, "mb_per_s": 4.2,
            "peak_kb": 64.0, "rate_text": "4.20 MB/s",
        },
        "chunk": {"skipped": True, "reason": "无 chunking"},
        "lint": {"error": True, "reason": "boom"},
    }
    meta = {
        "machine": "host-1", "platform": "Linux-test", "python": "3.12.0",
        "git_commit": "abc1234", "scale": "small", "repeat": 3,
        "command": "python scripts/bench_md.py --scale small",
        "notes": ["chunk 已跳过：无 chunking"],
    }
    report = mod.render_report(results, meta)
    assert "host-1" in report and "3.12.0" in report and "abc1234" in report
    assert "| convert | 12.50 | 13.00 | 4.200 | 4.20 MB/s | 64.0 | 完成 |" in report
    assert "跳过：无 chunking" in report
    assert "报错：boom" in report

    cmp = mod.compare_baseline(
        {"convert": {"median_ms": 130.0}},
        {"bench": {"convert": {"median_ms": 100.0}}},
        threshold_pct=20.0)
    text = mod.format_comparison(cmp)
    assert "基线比较" in text and "退化" in text and "+30.00%" in text
    empty = mod.format_comparison({"threshold_pct": 20.0, "rows": [], "regressions": [], "ok": True})
    assert "没有可与基线比较" in empty


def test_results_to_json_shape_and_skipped():
    mod = _mod()
    results = {
        "convert": {
            "median_ms": 1.0, "p90_ms": 2.0, "mb_per_s": 3.0, "peak_kb": 4.0,
            "skipped": False, "error": None,
        },
        "chunk": {"skipped": True, "reason": "无内核"},
        "lint": {"error": True, "reason": "bad"},
    }
    payload = mod.results_to_json(results)
    assert payload["bench"]["convert"] == {
        "median_ms": 1.0, "p90_ms": 2.0, "mb_per_s": 3.0, "peak_kb": 4.0}
    assert payload["bench"]["chunk"] == {"skipped": True, "reason": "无内核"}
    assert payload["bench"]["lint"] == {"error": True, "reason": "bad"}


def test_synth_generators_deterministic_and_html_conversion():
    mod = _mod()
    md1 = mod.synth_markdown(2000, seed=3)
    md2 = mod.synth_markdown(2000, seed=3)
    assert md1 == md2 and len(md1) >= 2000
    assert md1.startswith("# 合成基准文档 3")
    html1 = mod.synth_html(1500, seed=3)
    assert html1 == mod.synth_html(1500, seed=3)
    assert "<h2>" in html1 and len(html1) >= 1500
    out = mod.html_to_markdown(html1)
    assert "# 合成基准文档 3" in out
    assert "## 第" in out and "\n- " in out


def test_main_rejects_invalid_args_cleanly(capsys):
    mod = _mod()
    assert mod.main(["--only", "nope"]) == 1
    assert "未知基准项" in capsys.readouterr().err
    assert mod.main(["--repeat", "0"]) == 1
    assert "--repeat" in capsys.readouterr().err
    assert mod.main(["--check"]) == 1
    assert "--baseline" in capsys.readouterr().err
    assert mod.main(["--baseline", "missing.json"]) == 1
    assert "基线文件不存在" in capsys.readouterr().err
