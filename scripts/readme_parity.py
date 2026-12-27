# -*- coding: utf-8 -*-
"""中英文 README 结构对齐检查（纯标准库）。

比较 README.md 与 README.en.md 的标题树（#–### 级别）是否一一对应：
缺失的英文标题、缺失的中文标题、顺序是否一致；同时比对两文件里的「测试总数」数字。

标题文本在中英文间通常不同，因此对齐按「标题文本完全一致优先、同级标题按顺序配对」进行；
顺序不一致（同名标题在两文件中的相对顺序颠倒）单独报告。

用法：
  python scripts/readme_parity.py
  python scripts/readme_parity.py --check
  python scripts/readme_parity.py --zh README.md --en README.en.md --json
"""
import argparse
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*$")
OPEN_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
CLOSE_FENCE_RE = re.compile(r"^\s*([`~]{3,})\s*$")
TEST_COUNT_RE = re.compile(r"(\d+)\s*(?:tests?|passed|个测试|通过)", re.IGNORECASE)


def extract_headings(text, max_level=3):
    """返回 [(level, title)]，只保留 1..max_level 级标题，忽略围栏代码块内的 #。"""
    headings = []
    fence_char = None
    fence_len = 0
    for line in text.splitlines():
        if fence_char is not None:
            m = CLOSE_FENCE_RE.match(line)
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len:
                fence_char = None
            continue
        m = OPEN_FENCE_RE.match(line)
        if m:
            fence_char = m.group(1)[0]
            fence_len = len(m.group(1))
            continue
        m = HEADING_RE.match(line)
        if not m:
            continue
        level = len(m.group(1))
        if level > max_level:
            continue
        title = re.sub(r"[ \t]+#+[ \t]*$", "", m.group(2)).strip()
        if title:
            headings.append((level, title))
    return headings


def normalize_title(title):
    """标题归一化：小写、压缩空白，用于识别同名标题。"""
    return re.sub(r"\s+", " ", title.strip().lower())


def _match_score(a, b):
    if normalize_title(a[1]) == normalize_title(b[1]):
        return 100 + (1 if a[0] == b[0] else 0)
    if a[0] == b[0]:
        return 1
    return -10000


def align_headings(zh_headings, en_headings):
    """序列对齐：返回 (pairs, missing_en, missing_zh)。

    pairs 为 [(zh_index, en_index)]；未配对的 zh 标题进 missing_en，未配对的 en 标题进 missing_zh。
    """
    n, m = len(zh_headings), len(en_headings)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            score = _match_score(zh_headings[i - 1], en_headings[j - 1])
            best = dp[i - 1][j]
            if dp[i][j - 1] > best:
                best = dp[i][j - 1]
            if score > 0 and dp[i - 1][j - 1] + score > best:
                best = dp[i - 1][j - 1] + score
            dp[i][j] = best

    pairs = []
    i, j = n, m
    while i > 0 and j > 0:
        score = _match_score(zh_headings[i - 1], en_headings[j - 1])
        if dp[i][j] == dp[i - 1][j]:
            i -= 1
        elif dp[i][j] == dp[i][j - 1]:
            j -= 1
        elif score > 0 and dp[i][j] == dp[i - 1][j - 1] + score:
            pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        else:
            i -= 1
    pairs.reverse()
    matched_zh = {a for a, _ in pairs}
    matched_en = {b for _, b in pairs}
    missing_en = [zh_headings[k][1] for k in range(n) if k not in matched_zh]
    missing_zh = [en_headings[k][1] for k in range(m) if k not in matched_en]
    return pairs, missing_en, missing_zh


def order_is_consistent(zh_headings, en_headings):
    """同名标题在两文件中的相对顺序是否一致（检测章节顺序颠倒）。"""
    en_positions = {}
    for idx, (_level, title) in enumerate(en_headings):
        en_positions.setdefault(normalize_title(title), idx)
    positions = []
    for _level, title in zh_headings:
        key = normalize_title(title)
        if key in en_positions:
            positions.append(en_positions[key])
    return all(a < b for a, b in zip(positions, positions[1:]))


def find_test_counts(text):
    """抓取文中「测试总数」类数字，返回整数集合（抓不到则空集）。"""
    return {int(m.group(1)) for m in TEST_COUNT_RE.finditer(text)}


def compare_texts(zh_text, en_text):
    """比较中英文 README 文本，返回结构化结果。"""
    zh_headings = extract_headings(zh_text)
    en_headings = extract_headings(en_text)
    _pairs, missing_en, missing_zh = align_headings(zh_headings, en_headings)
    order_ok = order_is_consistent(zh_headings, en_headings)
    zh_counts = find_test_counts(zh_text)
    en_counts = find_test_counts(en_text)
    counts_ok = True
    if zh_counts and en_counts:
        counts_ok = zh_counts == en_counts
    return {
        "missing_en": missing_en,
        "missing_zh": missing_zh,
        "order_ok": order_ok,
        "zh_counts": sorted(zh_counts),
        "en_counts": sorted(en_counts),
        "counts_ok": counts_ok,
    }


def _read(path):
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError("文件不存在：%s" % path)
    return p.read_text(encoding="utf-8-sig")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="readme_parity",
        description="检查 README.md 与 README.en.md 的章节结构是否一一对应，并比对测试总数。",
    )
    parser.add_argument("--zh", default="README.md", help="中文 README 路径（默认 README.md）")
    parser.add_argument("--en", default="README.en.md", help="英文 README 路径（默认 README.en.md）")
    parser.add_argument("--json", action="store_true", help="输出 JSON：{missing_en, missing_zh, order_ok}")
    parser.add_argument("--check", action="store_true", help="存在不一致时退出码 1（默认 0）")
    args = parser.parse_args(argv)

    try:
        zh_text = _read(args.zh)
        en_text = _read(args.en)
    except (OSError, UnicodeDecodeError) as exc:
        print("错误：读取文件失败：%s" % exc, file=sys.stderr)
        return 1

    result = compare_texts(zh_text, en_text)
    has_issue = bool(result["missing_en"] or result["missing_zh"]
                     or not result["order_ok"] or not result["counts_ok"])

    if args.json:
        print(json.dumps({
            "missing_en": result["missing_en"],
            "missing_zh": result["missing_zh"],
            "order_ok": result["order_ok"],
        }, ensure_ascii=False))
    else:
        print("缺失的英文标题（%d）：" % len(result["missing_en"]))
        for title in result["missing_en"]:
            print("  - %s" % title)
        print("缺失的中文标题（%d）：" % len(result["missing_zh"]))
        for title in result["missing_zh"]:
            print("  - %s" % title)
        print("标题顺序一致：%s" % ("是" if result["order_ok"] else "否"))
        if result["counts_ok"]:
            print("测试总数一致：是（中文 %s / 英文 %s）" % (
                result["zh_counts"] or "未抓到", result["en_counts"] or "未抓到"))
        else:
            print("测试总数一致：否（中文 %s / 英文 %s）" % (
                result["zh_counts"], result["en_counts"]))

    if args.check and has_issue:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
