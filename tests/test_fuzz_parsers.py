"""确定性 fuzz 测试：畸形 Markdown 不得让解析器崩溃或丢内容。

固定随机种子（20261227），不引入新依赖；覆盖 md_lint / md_reorganizer /
fix_tables / convert 四个解析入口。
"""
import argparse
import random
import re
from collections import Counter

from conftest import load_script

SEED = 20261227
CASE_COUNT = 200

ZERO_WIDTH = ["\u200b", "\u200c", "\u200d", "\ufeff", "\u2060"]
LIST_MARKERS = ["-", "*", "+", "1.", "2)", "1.1.", "•", "◦"]


def _rand_text(rng, n):
    alphabet = "abcXYZ019 中文标点*_`|>-[]()!#~:\\\t\u4e2d\ufffd"
    return "".join(rng.choice(alphabet) for _ in range(n))


def _garbled_fences(rng):
    lines = []
    for _ in range(rng.randint(3, 20)):
        r = rng.random()
        if r < 0.35:
            fence = rng.choice(["```", "````", "~~~", "~~~~", "``", "` `"])
            info = rng.choice(["", "python", "中文", "```", "{x}"])
            lines.append(fence + info)
        elif r < 0.55:
            lines.append(rng.choice(["code line", "  | a | b |", "# not heading", "1. item"]))
        elif r < 0.75:
            lines.append(rng.choice(["```python", "~~~text", "``` "]))
        else:
            lines.append(_rand_text(rng, rng.randint(0, 40)))
    return "\n".join(lines) + rng.choice(["", "\n", "\n\n"])


def _nested_lists(rng):
    lines = []
    for _ in range(rng.randint(5, 30)):
        depth = rng.randint(0, 12)
        marker = rng.choice(LIST_MARKERS)
        indent = rng.choice([" " * depth, "\t" * depth, " \t" * (depth // 2)])
        body = _rand_text(rng, rng.randint(0, 30))
        lines.append(indent + marker + rng.choice([" ", ""]) + body)
    return "\n".join(lines)


def _broken_tables(rng):
    lines = []
    for _ in range(rng.randint(3, 18)):
        r = rng.random()
        if r < 0.7:
            ncols = rng.randint(0, 9)
            cells = [_rand_text(rng, rng.randint(0, 12)) for _ in range(ncols)]
            lead = rng.choice(["|", " |", "||", " |-"])
            trail = rng.choice(["|", " |", "||", ""])
            lines.append(lead + "|".join(cells) + trail)
        elif r < 0.85:
            lines.append(rng.choice(["| --- | --- |", "|---|---|", "| :-- | --: |", "|---|", "| |"]))
        else:
            lines.append(_rand_text(rng, rng.randint(10, 40)))
    return "\n".join(lines)


def _long_line(rng):
    n = rng.randint(2000, 8000)
    chunk = _rand_text(rng, n)
    if rng.random() < 0.4:
        chunk = chunk.replace(" ", "") + rng.choice(["| a | b |", "**未闭合", "[链接]("])
    return rng.choice(["", "# 标题\n"]) + chunk + rng.choice(["", "\n"])


def _unclosed_markup(rng):
    tokens = ["**", "__", "*", "_", "~~", "[", "](", "![", "`", "]( ", "<", ">", "\\"]
    lines = []
    for _ in range(rng.randint(2, 12)):
        parts = []
        for _ in range(rng.randint(1, 8)):
            parts.append(rng.choice(tokens) + _rand_text(rng, rng.randint(0, 15)))
        lines.append("".join(parts))
    return "\n".join(lines)


def _zero_width(rng):
    lines = []
    for _ in range(rng.randint(3, 15)):
        s = _rand_text(rng, rng.randint(0, 30))
        out = []
        for ch in s:
            out.append(ch)
            if rng.random() < 0.3:
                out.append(rng.choice(ZERO_WIDTH))
        if rng.random() < 0.3:
            out.insert(0, rng.choice(ZERO_WIDTH))
        lines.append("".join(out))
    return "\n".join(lines)


def _binary_decoded(rng):
    n = rng.randint(8, 200)
    raw = bytes(rng.randrange(256) for _ in range(n))
    return raw.decode("utf-8", errors="replace")


def _empty_or_blank(rng):
    return rng.choice(["", "\n", "   \n\t\n", "\r\n\r\n", "\ufeff", "\n\n\n\n"])


def _deep_quotes(rng):
    depth = rng.randint(50, 300)
    lines = []
    for _ in range(rng.randint(1, 5)):
        lines.append(">" * depth + " " + _rand_text(rng, rng.randint(0, 40)))
        if rng.random() < 0.5:
            lines.append(" " * rng.randint(0, depth) + rng.choice(LIST_MARKERS) + " 嵌套")
    return "\n".join(lines)


CATEGORIES = [
    _garbled_fences,
    _nested_lists,
    _broken_tables,
    _long_line,
    _unclosed_markup,
    _zero_width,
    _binary_decoded,
    _empty_or_blank,
    _deep_quotes,
]


def generate_cases(seed=SEED, count=CASE_COUNT):
    rng = random.Random(seed)
    cases = []
    for i in range(count):
        gen = CATEGORIES[i % len(CATEGORIES)]
        cases.append((gen.__name__.lstrip("_"), gen(rng)))
    return cases


def _lint_opt():
    return argparse.Namespace(
        source=None, source_ext=None, source_dir=None, recursive=False,
        fail_on="error", max_per_rule=3, ignore="",
    )


def _assert_lints_cleanly(md_lint, tmp_path, text, name):
    path = tmp_path / (name + ".md")
    path.write_bytes(text.encode("utf-8", errors="replace"))
    rep = md_lint.lint_file(str(path), _lint_opt())
    assert isinstance(rep.findings, list)
    assert rep.error is None, rep.error
    return rep


def _normalized_len(text):
    return len("".join(text.split()))


_CONTENT_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff\ufffd]")


def _content_counter(text):
    return Counter(_CONTENT_RE.sub("", text))


def _assert_same_content_class(original, first, second, label):
    assert isinstance(first, str) and isinstance(second, str)
    if second in (first, original):
        return
    assert _content_counter(second) == _content_counter(first), label
    assert _content_counter(first) == _content_counter(original), label
    n_orig, n_first = _normalized_len(original), _normalized_len(first)
    n_second = _normalized_len(second)
    tol = max(4, int(0.05 * n_orig))
    assert abs(n_first - n_orig) <= tol, label
    tol2 = max(4, int(0.05 * n_first))
    assert abs(n_second - n_first) <= tol2, label


def test_fuzz_lint(tmp_path):
    md_lint = load_script("md_lint")
    for i, (cat, text) in enumerate(generate_cases()):
        _assert_lints_cleanly(md_lint, tmp_path, text, f"lint_{i}_{cat}")


def test_fuzz_reorganize(tmp_path):
    mr = load_script("md_reorganizer")
    md_lint = load_script("md_lint")
    for i, (cat, text) in enumerate(generate_cases()):
        first = mr.reorganize(text, dedup=True, preserve_blanks=True)
        second = mr.reorganize(first, dedup=True, preserve_blanks=True)
        _assert_same_content_class(text, first, second, (cat, i))
        _assert_lints_cleanly(md_lint, tmp_path, first, f"reorg_{i}_{cat}")


def test_fuzz_fix_tables(tmp_path):
    ft = load_script("fix_tables")
    md_lint = load_script("md_lint")
    for i, (cat, text) in enumerate(generate_cases()):
        log = []
        out = ft.process_text(text, log, collapse=True)
        assert isinstance(out, str)
        assert isinstance(log, list)
        assert all(isinstance(x, str) for x in log)
        _assert_lints_cleanly(md_lint, tmp_path, out, f"tables_{i}_{cat}")


def test_fuzz_convert_md(tmp_path):
    cv = load_script("convert")
    md_lint = load_script("md_lint")
    for i, (cat, text) in enumerate(generate_cases()):
        src = tmp_path / f"src_{i}.md"
        src.write_text(text, encoding="utf-8")
        out_path = tmp_path / f"out_{i}.md"
        md = cv.convert_text(str(src), str(out_path), str(tmp_path / "assets"))
        assert isinstance(md, str)
        assert md == src.read_text(encoding="utf-8", errors="replace")
        _assert_lints_cleanly(md_lint, tmp_path, md, f"conv_{i}_{cat}")
