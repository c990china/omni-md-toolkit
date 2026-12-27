# -*- coding: utf-8 -*-
"""性能基准套件：对转换 / 分块 / 检索 / 体检跑可复现基准，输出 Markdown 报告。

纯标准库实现（time.perf_counter / tracemalloc），合成语料确定性生成，便于横向比较。

用法：
    python scripts/bench_md.py                              # medium 规模，Markdown 表格到 stdout
    python scripts/bench_md.py --scale small --repeat 3
    python scripts/bench_md.py --only convert,chunk --scale large
    python scripts/bench_md.py --json -o bench.json
    python scripts/bench_md.py -o REPORT.md
    python scripts/bench_md.py --json -o base.json
    python scripts/bench_md.py --baseline base.json --check [--threshold 20]

退出码：0 成功；1 基线比较退化超阈值 / 参数或基线文件错误；2 命令行参数错误。
"""
import argparse
import importlib.util
import json
import os
import platform
import statistics
import subprocess
import sys
import time
import tracemalloc
from html.parser import HTMLParser

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.abspath(os.path.join(HERE, "..", "src"))
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)

BENCH_NAMES = ["convert", "chunk", "search", "lint"]

SCALES = {
    "small": {
        "convert_files": 6, "convert_min": 1024, "convert_step": 8192,
        "chunk_chars": 20000, "search_docs": 12, "search_doc_chars": 3000,
        "queries": 20, "lint_docs": 6, "lint_doc_chars": 6000,
    },
    "medium": {
        "convert_files": 10, "convert_min": 2048, "convert_step": 16384,
        "chunk_chars": 50000, "search_docs": 20, "search_doc_chars": 10000,
        "queries": 30, "lint_docs": 8, "lint_doc_chars": 12000,
    },
    "large": {
        "convert_files": 10, "convert_min": 8192, "convert_step": 32768,
        "chunk_chars": 100000, "search_docs": 30, "search_doc_chars": 20000,
        "queries": 40, "lint_docs": 12, "lint_doc_chars": 20000,
    },
}

_WORDS = (
    "markdown conversion pipeline chunk retrieval corpus document heading table "
    "markdown 转换 流水线 分块 检索 语料 文档 标题 表格 质量 门禁 复现 基准"
).split()


# ---------------------------------------------------------------- 纯函数：统计

def percentile(values, pct):
    """线性插值百分位数；空列表抛 ValueError。"""
    if not values:
        raise ValueError("values 不能为空")
    data = sorted(values)
    if len(data) == 1:
        return float(data[0])
    pos = (len(data) - 1) * (pct / 100.0)
    lo = int(pos)
    hi = min(lo + 1, len(data) - 1)
    frac = pos - lo
    return float(data[lo] + (data[hi] - data[lo]) * frac)


def summarize(durations_ms, repeat=1, bytes_processed=0, peak_kb=0.0):
    """把重复测量的毫秒耗时汇总为基准结果字典。"""
    times = [float(x) for x in durations_ms]
    if not times:
        raise ValueError("durations_ms 不能为空")
    median_ms = float(statistics.median(times))
    result = {
        "median_ms": round(median_ms, 4),
        "p90_ms": round(percentile(times, 90), 4),
        "mb_per_s": 0.0,
        "peak_kb": round(float(peak_kb), 1),
    }
    if median_ms > 0 and bytes_processed > 0:
        result["mb_per_s"] = round((bytes_processed / (1024.0 * 1024.0)) / (median_ms / 1000.0), 3)
    return result


def rate_per_sec(count, median_ms):
    """按中位耗时（毫秒）计算每秒完成量。"""
    if median_ms <= 0 or count <= 0:
        return 0.0
    return round(count / (median_ms / 1000.0), 2)


# ---------------------------------------------------------------- 纯函数：基线比较

def _baseline_entries(baseline):
    if isinstance(baseline, dict) and isinstance(baseline.get("bench"), dict):
        return baseline["bench"]
    if isinstance(baseline, dict):
        return baseline
    raise ValueError("基线文件格式错误：需要包含 bench 对象的 JSON")


def compare_baseline(current, baseline, threshold_pct=20.0):
    """比较当前结果与基线；退化百分比 > threshold_pct 记为退化。

    返回 {"ok": bool, "regressions": [...], "rows": [...], "threshold_pct": float}。
    当前项跳过/报错、基线缺失或无有效中位耗时的项不参与判定。
    """
    base_entries = _baseline_entries(baseline)
    regressions = []
    rows = []
    for name in sorted(current):
        cur = current[name]
        if not isinstance(cur, dict) or cur.get("skipped") or cur.get("error"):
            continue
        cur_ms = cur.get("median_ms")
        base = base_entries.get(name)
        if not isinstance(base, dict):
            continue
        base_ms = base.get("median_ms")
        if not isinstance(base_ms, (int, float)) or base_ms <= 0:
            continue
        if not isinstance(cur_ms, (int, float)):
            continue
        delta_pct = (cur_ms - base_ms) / base_ms * 100.0
        regressed = delta_pct > threshold_pct
        row = {
            "name": name,
            "baseline_ms": round(float(base_ms), 4),
            "current_ms": round(float(cur_ms), 4),
            "delta_pct": round(delta_pct, 2),
            "regressed": regressed,
        }
        rows.append(row)
        if regressed:
            regressions.append(row)
    return {
        "ok": not regressions,
        "regressions": regressions,
        "rows": rows,
        "threshold_pct": float(threshold_pct),
    }


def format_comparison(comparison):
    """把基线比较结果渲染为 Markdown 片段。"""
    lines = ["", "## 基线比较", "",
             "阈值：退化超过 %.1f%% 判为失败" % comparison["threshold_pct"], ""]
    rows = comparison.get("rows") or []
    if not rows:
        lines.append("没有可与基线比较的基准项。")
        return "\n".join(lines) + "\n"
    lines.append("| 基准 | 基线 median_ms | 当前 median_ms | 变化 | 结论 |")
    lines.append("| --- | ---: | ---: | ---: | --- |")
    for r in rows:
        verdict = "退化" if r["regressed"] else "正常"
        lines.append("| %s | %.2f | %.2f | %+.2f%% | %s |" % (
            r["name"], r["baseline_ms"], r["current_ms"], r["delta_pct"], verdict))
    lines.append("")
    lines.append("结论：%s" % ("发现退化" if comparison["regressions"] else "全部通过"))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 纯函数：报告渲染

def render_report(results, meta):
    """把结果与机器信息渲染为 Markdown 报告。results 为 name -> dict。"""
    lines = ["# omni-md-toolkit 性能基准报告", ""]
    lines.append("- 机器：%s（%s）" % (meta.get("machine", "unknown"), meta.get("platform", "unknown")))
    lines.append("- Python：%s" % meta.get("python", "unknown"))
    lines.append("- git commit：%s" % meta.get("git_commit", "unknown"))
    lines.append("- 规模：%s，重复次数：%s" % (meta.get("scale", "unknown"), meta.get("repeat", "unknown")))
    lines.append("- 生成命令：`%s`" % meta.get("command", "python scripts/bench_md.py"))
    lines.append("")
    lines.append("| 基准 | median_ms | p90_ms | MB/s | 速率 | peak_kb | 状态 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | --- |")
    for name in BENCH_NAMES:
        if name not in results:
            continue
        r = results[name]
        if r.get("skipped"):
            lines.append("| %s | - | - | - | - | - | 跳过：%s |" % (name, r.get("reason", "")))
            continue
        if r.get("error"):
            lines.append("| %s | - | - | - | - | - | 报错：%s |" % (name, r.get("reason", r.get("error"))))
            continue
        rate = r.get("rate_text", "-")
        lines.append("| %s | %.2f | %.2f | %.3f | %s | %.1f | 完成 |" % (
            name, r.get("median_ms", 0.0), r.get("p90_ms", 0.0),
            r.get("mb_per_s", 0.0), rate, r.get("peak_kb", 0.0)))
    notes = [line for line in meta.get("notes", []) if line]
    if notes:
        lines.append("")
        lines.append("说明：")
        for note in notes:
            lines.append("- %s" % note)
    lines.append("")
    return "\n".join(lines)


def results_to_json(results):
    """按 --json 约定输出 {bench: {name: {...}}}。跳过/报错项保留原因字段。"""
    bench = {}
    for name in BENCH_NAMES:
        if name not in results:
            continue
        r = results[name]
        if r.get("skipped"):
            bench[name] = {"skipped": True, "reason": r.get("reason", "")}
        elif r.get("error"):
            bench[name] = {"error": True, "reason": r.get("reason", r.get("error", ""))}
        else:
            entry = {
                "median_ms": r.get("median_ms", 0.0),
                "p90_ms": r.get("p90_ms", 0.0),
                "mb_per_s": r.get("mb_per_s", 0.0),
                "peak_kb": r.get("peak_kb", 0.0),
            }
            for extra in ("chunks_per_s", "qps", "docs_per_s"):
                if extra in r:
                    entry[extra] = r[extra]
            bench[name] = entry
    return {"bench": bench}


# ---------------------------------------------------------------- 合成语料

def synth_markdown(chars, seed=0):
    """确定性生成约 chars 字符的 Markdown（标题、段落、列表、表格、代码块）。"""
    parts = ["# 合成基准文档 %d\n\n" % seed]
    size = len(parts[0])
    n = 0
    while size < chars:
        n += 1
        idx = (seed + n) % len(_WORDS)
        block = []
        block.append("## 第 %d 节 %s\n\n" % (n, _WORDS[idx]))
        para = " ".join(_WORDS[(idx + k) % len(_WORDS)] for k in range(24))
        block.append(para + "。\n\n")
        block.append("- %s\n- %s\n- %s\n\n" % (
            _WORDS[(idx + 1) % len(_WORDS)],
            _WORDS[(idx + 3) % len(_WORDS)],
            _WORDS[(idx + 5) % len(_WORDS)]))
        if n % 3 == 0:
            block.append("| 列A | 列B | 列C |\n| --- | --- | --- |\n"
                         "| %s | %d | ok |\n| %s | %d | ok |\n\n" % (
                             _WORDS[idx], n, _WORDS[(idx + 2) % len(_WORDS)], n + 1))
        if n % 4 == 0:
            block.append("```python\nvalue = %d  # %s\nprint(value)\n```\n\n" % (
                n, _WORDS[idx]))
        chunk = "".join(block)
        parts.append(chunk)
        size += len(chunk)
    return "".join(parts)


def synth_html(chars, seed=0):
    """确定性生成约 chars 字符的 HTML 文档。"""
    parts = ["<html><body><h1>合成基准文档 %d</h1>\n" % seed]
    size = len(parts[0])
    n = 0
    while size < chars:
        n += 1
        idx = (seed + n) % len(_WORDS)
        para = " ".join(_WORDS[(idx + k) % len(_WORDS)] for k in range(20))
        chunk = ("<h2>第 %d 节 %s</h2>\n<p>%s。</p>\n"
                 "<ul><li>%s</li><li>%s</li></ul>\n") % (
            n, _WORDS[idx], para,
            _WORDS[(idx + 1) % len(_WORDS)],
            _WORDS[(idx + 3) % len(_WORDS)])
        if n % 3 == 0:
            chunk += ("<table><tr><th>列A</th><th>列B</th></tr>"
                      "<tr><td>%s</td><td>%d</td></tr></table>\n") % (_WORDS[idx], n)
        parts.append(chunk)
        size += len(chunk)
    parts.append("</body></html>\n")
    return "".join(parts)


class _HtmlToMd(HTMLParser):
    """极简 HTML → Markdown（仅覆盖基准合成语料用到的标签）。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self._in_code = False

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.out.append("\n" + "#" * int(tag[1]) + " ")
        elif tag == "p":
            self.out.append("\n\n")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag == "tr":
            self.out.append("\n| ")
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag == "pre":
            self.out.append("\n```\n")
            self._in_code = True

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "table"):
            self.out.append("\n")
        elif tag == "pre":
            self.out.append("\n```\n")
            self._in_code = False

    def handle_data(self, data):
        text = data.strip()
        if text:
            self.out.append(text)


def html_to_markdown(html):
    parser = _HtmlToMd()
    parser.feed(html)
    parser.close()
    return "".join(parser.out)


# ---------------------------------------------------------------- 加载兄弟模块

def load_sibling(name):
    """按文件路径加载 scripts/<name>.py；不存在或加载失败返回 None。"""
    path = os.path.join(HERE, name + ".py")
    if not os.path.isfile(path):
        return None
    try:
        spec = importlib.util.spec_from_file_location("omdt_bench_" + name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def _load_chunking():
    try:
        from omni_md_toolkit.chunking import chunk_markdown
        return chunk_markdown
    except Exception:
        return None


# ---------------------------------------------------------------- 测量与基准项

def measure(fn, repeat):
    """重复执行 fn，返回 (每次毫秒列表, 峰值 KB, 最后一次返回值)。"""
    repeat = max(1, int(repeat))
    times = []
    peak_kb = 0.0
    last = None
    for _ in range(repeat):
        tracemalloc.start()
        t0 = time.perf_counter()
        try:
            last = fn()
            elapsed = time.perf_counter() - t0
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        times.append(elapsed * 1000.0)
        peak_kb = max(peak_kb, peak / 1024.0)
    return times, peak_kb, last


def _finish(name, times, peak_kb, bytes_processed, count=None, rate_key=None):
    summary = summarize(times, bytes_processed=bytes_processed, peak_kb=peak_kb)
    summary["skipped"] = False
    summary["error"] = None
    if rate_key and count is not None:
        summary[rate_key] = rate_per_sec(count, summary["median_ms"])
        summary["rate_text"] = "%s %.0f/s" % (rate_key, summary[rate_key])
    elif bytes_processed > 0:
        summary["rate_text"] = "%.2f MB/s" % summary["mb_per_s"]
    else:
        summary["rate_text"] = "-"
    return summary


def bench_convert(cfg, repeat):
    md_mod = load_sibling("md_reorganizer")
    docs = []
    total_bytes = 0
    for i in range(cfg["convert_files"]):
        size = min(cfg["convert_min"] + i * cfg["convert_step"],
                   cfg["convert_min"] + cfg["convert_files"] * cfg["convert_step"] // 2)
        if i % 2 == 0:
            text = synth_markdown(size, seed=i)
            kind = "md"
        else:
            text = synth_html(size, seed=i)
            kind = "html"
        total_bytes += len(text.encode("utf-8"))
        docs.append((kind, text))

    def run_once():
        outs = []
        for kind, text in docs:
            if kind == "md":
                if md_mod is not None:
                    outs.append(md_mod.reorganize(text))
                else:
                    outs.append(text)
            else:
                outs.append(html_to_markdown(text))
        return outs

    times, peak_kb, _ = measure(run_once, repeat)
    res = _finish("convert", times, peak_kb, total_bytes)
    if md_mod is None:
        res["note"] = "md_reorganizer 不可用，Markdown 部分仅原样透传"
    return res


def bench_chunk(cfg, repeat):
    chunk_markdown = _load_chunking()
    if chunk_markdown is None:
        return {"skipped": True, "reason": "main 尚无 chunking 内核（omni_md_toolkit.chunking）"}
    doc = synth_markdown(cfg["chunk_chars"], seed=7)
    doc_bytes = len(doc.encode("utf-8"))

    def run_once():
        return chunk_markdown(doc, strategy="heading", max_chars=2000, overlap_chars=200)

    times, peak_kb, last = measure(run_once, repeat)
    res = _finish("chunk", times, peak_kb, doc_bytes,
                  count=len(last) if last is not None else 0, rate_key="chunks_per_s")
    return res


def _load_bm25():
    try:
        from omni_md_toolkit.bm25 import BM25Index
        return BM25Index
    except Exception:
        return None


def bench_search(cfg, repeat):
    docs = [synth_markdown(cfg["search_doc_chars"], seed=100 + i)
            for i in range(cfg["search_docs"])]
    total_bytes = sum(len(d.encode("utf-8")) for d in docs)
    query_texts = []
    for i in range(cfg["queries"]):
        idx = i % len(_WORDS)
        query_texts.append(" ".join(_WORDS[(idx + k) % len(_WORDS)] for k in range(3)))

    bm25_cls = _load_bm25()
    search_mod = None if bm25_cls is not None else load_sibling("search_md")
    if bm25_cls is None and search_mod is None:
        return {"skipped": True, "reason": "main 尚无检索模块（bm25 / search_md 均不可用）"}

    if bm25_cls is not None:
        index = bm25_cls(docs)

        def run_once():
            hits = 0
            for q in query_texts:
                hits += len(index.search(q, top_k=5))
            return hits

        note = "使用 omni_md_toolkit.bm25.BM25Index 在合成语料上检索"
    else:
        matchers = [search_mod.build_matcher(q, False, False, False) for q in query_texts]
        line_docs = [d.splitlines() for d in docs]

        def run_once():
            hits = 0
            for rx in matchers:
                for lines in line_docs:
                    for line in lines:
                        if rx.search(line):
                            hits += 1
            return hits

        note = "使用 scripts/search_md.py 的 build_matcher 在内存合成语料上检索"

    times, peak_kb, _ = measure(run_once, repeat)
    res = _finish("search", times, peak_kb, total_bytes,
                  count=len(query_texts), rate_key="qps")
    res["note"] = note
    return res


def bench_lint(cfg, repeat):
    lint_mod = load_sibling("md_lint")
    if lint_mod is None:
        return {"skipped": True, "reason": "main 尚无 md_lint（scripts/md_lint.py 不可用）"}
    docs = [synth_markdown(cfg["lint_doc_chars"], seed=200 + i)
            for i in range(cfg["lint_docs"])]
    total_bytes = sum(len(d.encode("utf-8")) for d in docs)
    opt = argparse.Namespace(source=None, source_ext=None, source_dir=None)

    def run_once():
        findings = 0
        for i, text in enumerate(docs):
            rep = lint_mod.Report("synth_%d.md" % i, None)
            lint_mod.scan_text(text, text.encode("utf-8"), rep, opt)
            findings += len(rep.findings)
        return findings

    times, peak_kb, _ = measure(run_once, repeat)
    res = _finish("lint", times, peak_kb, total_bytes,
                  count=len(docs), rate_key="docs_per_s")
    return res


BENCH_FUNCS = {
    "convert": bench_convert,
    "chunk": bench_chunk,
    "search": bench_search,
    "lint": bench_lint,
}


def run_bench(only=None, scale="medium", repeat=3):
    """运行所选基准；单项异常只记录不中断其它项。"""
    names = [n for n in BENCH_NAMES if only is None or n in only]
    cfg = SCALES[scale]
    results = {}
    notes = []
    for name in names:
        try:
            res = BENCH_FUNCS[name](cfg, repeat)
        except Exception as exc:
            res = {"error": True, "reason": "%s: %s" % (type(exc).__name__, exc)}
        else:
            if res.get("note"):
                notes.append("%s：%s" % (name, res["note"]))
        if res.get("skipped"):
            notes.append("%s 已跳过：%s" % (name, res.get("reason", "")))
        elif res.get("error"):
            notes.append("%s 测量失败：%s" % (name, res.get("reason", "")))
        results[name] = res
    return results, notes


def git_commit():
    try:
        out = subprocess.run(
            ["git", "-C", os.path.dirname(HERE), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        pass
    return "unknown"


def build_meta(scale, repeat, command, notes):
    return {
        "machine": platform.node(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "git_commit": git_commit(),
        "scale": scale,
        "repeat": repeat,
        "command": command,
        "notes": notes,
    }


# ---------------------------------------------------------------- 命令行

def build_parser():
    p = argparse.ArgumentParser(
        prog="bench_md.py",
        description="性能基准套件：转换 / 分块 / 检索 / 体检（纯标准库，合成语料可复现）",
    )
    p.add_argument("--only", default=None,
                   help="只跑指定基准项，逗号分隔（可选：%s）" % ", ".join(BENCH_NAMES))
    p.add_argument("--scale", default="medium", choices=sorted(SCALES),
                   help="合成语料规模（默认 medium）")
    p.add_argument("--repeat", type=int, default=3, help="每项重复次数，取中位数（默认 3）")
    p.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    p.add_argument("-o", "--output", default=None, help="结果写入文件（默认打印到 stdout）")
    p.add_argument("--baseline", default=None, help="基线 JSON 文件（--json 输出格式）")
    p.add_argument("--check", action="store_true", help="配合 --baseline：退化超阈值时退出码 1")
    p.add_argument("--threshold", type=float, default=20.0,
                   help="退化阈值百分比（默认 20）")
    return p


def _die(msg):
    print("错误：%s" % msg, file=sys.stderr)
    return 1


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.repeat < 1:
        return _die("--repeat 必须 >= 1")
    if args.threshold < 0:
        return _die("--threshold 不能为负数")
    only = None
    if args.only:
        only = [x.strip() for x in args.only.split(",") if x.strip()]
        unknown = [x for x in only if x not in BENCH_NAMES]
        if unknown:
            return _die("未知基准项：%s（可选：%s）" % (
                ", ".join(unknown), ", ".join(BENCH_NAMES)))
    if args.check and not args.baseline:
        return _die("--check 需要同时提供 --baseline FILE.json")

    baseline = None
    if args.baseline:
        try:
            with open(args.baseline, "r", encoding="utf-8") as fh:
                baseline = json.load(fh)
        except FileNotFoundError:
            return _die("基线文件不存在：%s" % args.baseline)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return _die("无法读取基线文件 %s：%s" % (args.baseline, exc))
        try:
            _baseline_entries(baseline)
        except ValueError as exc:
            return _die(str(exc))

    command = "python scripts/bench_md.py " + " ".join(sys.argv[1:]).strip()
    results, notes = run_bench(only=only, scale=args.scale, repeat=args.repeat)
    meta = build_meta(args.scale, args.repeat, command.strip(), notes)

    comparison = None
    if baseline is not None:
        comparison = compare_baseline(results, baseline, threshold_pct=args.threshold)

    if args.json:
        payload = results_to_json(results)
        if comparison is not None:
            payload["comparison"] = comparison
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    else:
        text = render_report(results, meta)
        if comparison is not None:
            text += format_comparison(comparison)

    if args.output:
        parent = os.path.dirname(os.path.abspath(args.output))
        if parent and not os.path.isdir(parent):
            try:
                os.makedirs(parent, exist_ok=True)
            except OSError as exc:
                return _die("无法创建输出目录 %s：%s" % (parent, exc))
        try:
            with open(args.output, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        except OSError as exc:
            return _die("无法写入输出文件 %s：%s" % (args.output, exc))
    else:
        sys.stdout.write(text)

    if comparison is not None and args.check and not comparison["ok"]:
        names = ", ".join(r["name"] for r in comparison["regressions"])
        print("基线检查失败：%s 退化超过 %.1f%%" % (names, args.threshold), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
