# -*- coding: utf-8 -*-
"""语料去重：SimHash / MinHash 内核与 dedupe_md 脚本行为。"""
import json

import pytest

from conftest import load_script
from omni_md_toolkit import dedupe

TOPIC_COOKING = (
    "红烧肉的做法：五花肉切块焯水，热锅下冰糖炒出糖色，加入生抽老抽和料酒，"
    "再放葱姜八角桂皮，加水没过肉块，小火慢炖一个小时，最后大火收汁即可出锅。"
    "火候和糖色是关键，肉块要肥瘦相间，炖煮时间不够会硬，太久又会散。"
)
TOPIC_ASTRONOMY = (
    "银河系是一个棒旋星系，直径约十万光年，包含数千亿颗恒星。太阳位于猎户臂内侧，"
    "距离银心约两万六千光年。暗物质晕包围着星系盘，其引力维系着外围恒星的旋转速度。"
    "天文学家利用红外巡天与射电望远镜观测氢线，绘制星系旋臂与分子云分布图。"
)


def test_identical_texts_similarity_is_one():
    a = dedupe.simhash64(TOPIC_COOKING)
    b = dedupe.simhash64(TOPIC_COOKING)
    assert dedupe.hamming(a, b) == 0
    assert dedupe.similarity(a, b) == 1.0


def test_added_different_text_lowers_similarity():
    base = dedupe.simhash64(TOPIC_COOKING)
    extended = dedupe.simhash64(TOPIC_COOKING + " " + TOPIC_ASTRONOMY)
    sim = dedupe.similarity(base, extended)
    assert sim < 1.0
    assert sim >= 0.0


def test_different_topics_not_grouped_at_default_threshold():
    fps = [dedupe.simhash64(TOPIC_COOKING), dedupe.simhash64(TOPIC_ASTRONOMY)]
    sim = dedupe.similarity(fps[0], fps[1])
    assert sim < 0.92
    assert dedupe.cluster_fingerprints(fps, threshold=0.92) == []


def test_threshold_boundary_is_inclusive():
    base_text = TOPIC_COOKING
    modified_text = TOPIC_COOKING.replace("小火慢炖一个小时", "中火慢炖四十分钟")
    fps = [dedupe.simhash64(base_text), dedupe.simhash64(modified_text)]
    sim = dedupe.similarity(fps[0], fps[1])
    assert 0.0 < sim < 1.0
    # 恰好等于阈值：归为一组
    grouped = dedupe.cluster_fingerprints(fps, threshold=sim)
    assert len(grouped) == 1 and grouped[0]["members"][0]["index"] == 1
    assert grouped[0]["members"][0]["similarity"] == pytest.approx(sim)
    # 阈值略高于相似度：不归组
    assert dedupe.cluster_fingerprints(fps, threshold=min(1.0, sim + 1e-6)) == []


def test_fingerprint_is_stable_across_calls():
    text = TOPIC_ASTRONOMY
    assert dedupe.simhash64(text) == dedupe.simhash64(text)
    assert dedupe.minhash(text) == dedupe.minhash(text)
    assert dedupe.fingerprint(text, "simhash") == dedupe.simhash64(text)
    assert dedupe.fingerprint(text, "minhash") == dedupe.minhash(text)


def test_empty_text_handled():
    assert dedupe.simhash64("") == 0
    assert dedupe.similarity(0, 0) == 1.0
    assert dedupe.minhash("") == tuple(0 for _ in range(dedupe.MINHASH_NUM_HASHES))
    assert dedupe.similarity(dedupe.minhash(""), dedupe.minhash("")) == 1.0
    assert dedupe.normalize_text("") == ""
    assert dedupe.normalize_text("  \n\t ") == ""


def test_minhash_similarity_behavior():
    same = dedupe.minhash(TOPIC_COOKING)
    near = dedupe.minhash(TOPIC_COOKING + " " + TOPIC_ASTRONOMY)
    diff = dedupe.minhash(TOPIC_ASTRONOMY)
    assert len(same) == 128
    assert dedupe.similarity(same, same) == 1.0
    assert dedupe.similarity(same, diff) < 0.5
    assert 0.0 <= dedupe.similarity(same, near) <= 1.0
    with pytest.raises(ValueError):
        dedupe.similarity(same, dedupe.minhash(TOPIC_COOKING, num_hashes=64))


def test_normalize_text_strips_html_and_code_blocks():
    raw = (
        "<!-- 注释 -->\n<html><body><p>正文 内容</p></body></html>\n"
        "```python\nprint('noise')\n```\n"
        "还有 `inline` 片段。"
    )
    stripped = dedupe.normalize_text(raw)
    assert "注释" not in stripped and "print" not in stripped
    assert "inline" not in stripped and "正文" in stripped
    kept = dedupe.normalize_text(raw, keep_code=True)
    assert "print('noise')" in kept and "inline" in kept
    assert "<p>" not in kept and "注释" not in kept


# ---------------------------------------------------------------- 脚本行为

def test_script_empty_dir(tmp_path, capsys):
    script = load_script("dedupe_md")
    rc = script.main([str(tmp_path)])
    assert rc == 0
    assert "未找到任何 .md" in capsys.readouterr().out


def test_script_single_file_no_groups(tmp_path, capsys):
    script = load_script("dedupe_md")
    md = tmp_path / "only.md"
    md.write_text(TOPIC_COOKING, encoding="utf-8")
    out_json = tmp_path / "groups.json"
    rc = script.main([str(md), "--json", str(out_json)])
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["total_files"] == 1
    assert report["duplicate_groups"] == 0
    assert report["groups"] == []
    assert "发现 0 组重复" in capsys.readouterr().out


def test_script_groups_exact_copies_and_writes_json(tmp_path):
    script = load_script("dedupe_md")
    (tmp_path / "a.md").write_text(TOPIC_COOKING, encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.md").write_text(TOPIC_COOKING, encoding="utf-8")
    (tmp_path / "c.md").write_text(TOPIC_ASTRONOMY, encoding="utf-8")
    out_json = tmp_path / "groups.json"

    rc = script.main([str(tmp_path), "-r", "--json", str(out_json)])
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["total_files"] == 3
    assert report["duplicate_groups"] == 1
    assert len(report["groups"]) == 1
    group = report["groups"][0]
    rep = group["representative"]
    assert rep.endswith("a.md")
    assert len(group["duplicates"]) == 1
    dup = group["duplicates"][0]
    assert dup.replace("\\", "/").endswith("sub/b.md")
    assert group["similarities"][dup] == pytest.approx(1.0)
    assert group["min_similarity"] == pytest.approx(1.0)
    # 非递归时不应发现子目录里的副本
    out_json2 = tmp_path / "groups2.json"
    rc = script.main([str(tmp_path), "--json", str(out_json2)])
    assert rc == 0
    assert json.loads(out_json2.read_text(encoding="utf-8"))["duplicate_groups"] == 0


def test_script_skips_binary_and_non_utf8_files(tmp_path, capsys):
    script = load_script("dedupe_md")
    (tmp_path / "ok1.md").write_text(TOPIC_COOKING, encoding="utf-8")
    (tmp_path / "ok2.md").write_text(TOPIC_COOKING, encoding="utf-8")
    (tmp_path / "blob.md").write_bytes(b"\x00\x01\x02binary\x00data")
    (tmp_path / "gbk.md").write_bytes("中文但不是UTF8".encode("gbk"))
    out_json = tmp_path / "groups.json"
    rc = script.main([str(tmp_path), "--json", str(out_json)])
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["total_files"] == 2
    assert len(report["skipped_files"]) == 2
    assert report["duplicate_groups"] == 1
    assert "跳过 2 个" in capsys.readouterr().out


def test_script_delete_requires_confirm(tmp_path):
    script = load_script("dedupe_md")
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text(TOPIC_COOKING, encoding="utf-8")
    b.write_text(TOPIC_COOKING, encoding="utf-8")
    rc = script.main([str(tmp_path), "--delete"])
    assert rc == 2
    assert a.exists() and b.exists()


def test_script_delete_with_confirm_keeps_representative(tmp_path):
    script = load_script("dedupe_md")
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text(TOPIC_COOKING, encoding="utf-8")
    b.write_text(TOPIC_COOKING, encoding="utf-8")
    rc = script.main([str(tmp_path), "--delete", "--confirm"])
    assert rc == 0
    assert a.exists()
    assert not b.exists()


def test_script_minhash_and_keep_code_options(tmp_path):
    script = load_script("dedupe_md")
    doc = "```python\nprint('same code')\n```\n" + TOPIC_COOKING
    (tmp_path / "a.md").write_text(doc, encoding="utf-8")
    (tmp_path / "b.md").write_text(doc, encoding="utf-8")
    out_json = tmp_path / "groups.json"
    rc = script.main([str(tmp_path), "--algo", "minhash", "--keep-code",
                      "--json", str(out_json)])
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["algo"] == "minhash"
    assert report["duplicate_groups"] == 1


def test_script_missing_input_returns_error(tmp_path, capsys):
    script = load_script("dedupe_md")
    rc = script.main([str(tmp_path / "nope.md")])
    assert rc == 1
    assert "路径不存在" in capsys.readouterr().err
