# -*- coding: utf-8 -*-
"""Markdown 语料统计（只读扫描，绝不修改任何文件）。

给一个 md 语料目录做总览统计，帮助判断语料规模与质量、指导分块参数。
纯标准库实现。

用法：
  python scripts/corpus_stats.py --dir ./docs
  python scripts/corpus_stats.py --dir ./docs --recursive --json
  python scripts/corpus_stats.py a.md b.md --lang
  python scripts/corpus_stats.py --dir ./docs --csv stats.csv
  python scripts/corpus_stats.py --dir ./docs --chunk-preview --chunk-max-chars 1200

常用开关：
  --dir DIR                 语料目录（也可用位置参数传文件/目录列表）
  -r, --recursive           目录递归子目录
  --all                     包含非 .md/.markdown 文件（默认忽略）
  --max-chars N             超长单文件阈值（默认 200000）
  --lang                    人类可读输出额外打印语言占比
  --json                    输出结构化 JSON
  --csv [FILE]              导出逐文件明细 CSV（省略 FILE 则写到 stdout）
  --chunk-preview           对抽样文件试分块（仅当分块内核存在时）
  --chunk-max-chars N       试分块的目标块字符上限（默认 1200）
  --chunk-sample N          试分块抽样文件数（默认 5）

退出码：
  0 成功（空目录也返回 0）
  2 参数或路径错误
"""
import argparse
import csv
import importlib.util
import inspect
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

MD_EXTS = (".md", ".markdown")
DEFAULT_MAX_CHARS = 200000
DEFAULT_CHUNK_MAX_CHARS = 1200
DEFAULT_CHUNK_SAMPLE = 5

RE_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
RE_FENCE_LINE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
RE_TABLE_SEP = re.compile(r"^\s{0,3}\|?\s*:?-{1,}:?\s*(?:\|\s*:?-{1,}:?\s*)+\|?\s*$")
RE_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
RE_LINK = re.compile(r"\[[^\]]*\]\([^)]*\)")
RE_CJK = re.compile(r"[\u4e00-\u9fff]")
RE_LATIN = re.compile(r"[A-Za-z]")
RE_LATIN_WORD = re.compile(r"[A-Za-z]+")
RE_NUMBER = re.compile(r"\d+(?:\.\d+)?")

CSV_FIELDS = [
    "path", "chars", "lines", "h1", "h2", "h3",
    "code_fences", "tables", "images", "links",
    "empty", "oversize", "unfinished",
    "cjk_chars", "latin_chars",
]


# ---------------------------------------------------------------- 单文件分析

def _is_fence_open(fm):
    """排除段落里的内联反引号误配：反引号围栏的 info string 不能再含反引号。"""
    marker = fm.group(1)
    if marker[0] == "`" and "`" in fm.group(2):
        return False
    return True


def analyze_markdown(text):
    """返回 (结构统计 dict, 是否含孤标题, 标题计数 dict)。"""
    lines = text.splitlines()
    heading_counts = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
    heading_positions = []
    code_fences = 0
    tables = 0
    images = 0
    links = 0
    in_fence = False
    fence_char = ""
    fence_len = 0
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        fm = RE_FENCE_LINE.match(line)
        if in_fence:
            if (fm and fm.group(1)[0] == fence_char
                    and len(fm.group(1)) >= fence_len
                    and fm.group(2).strip() == ""):
                in_fence = False
            i += 1
            continue
        if fm and _is_fence_open(fm):
            in_fence = True
            fence_char = fm.group(1)[0]
            fence_len = len(fm.group(1))
            code_fences += 1
            i += 1
            continue

        hm = RE_HEADING.match(line)
        if hm:
            level = len(hm.group(1))
            heading_counts[level] += 1
            heading_positions.append(i)
            i += 1
            continue

        if "|" in line and i + 1 < n and RE_TABLE_SEP.match(lines[i + 1]):
            tables += 1
            i += 2
            while (i < n and lines[i].strip() and "|" in lines[i]
                   and not RE_HEADING.match(lines[i])
                   and not RE_FENCE_LINE.match(lines[i])):
                i += 1
            continue

        images += len(RE_IMAGE.findall(line))
        links += len(RE_LINK.findall(RE_IMAGE.sub("", line)))
        i += 1

    # 孤标题：最后一个非空行本身是标题，后面没有任何正文（疑似写到一半截断）
    orphan_heading = False
    last_nonblank = None
    for idx in range(n - 1, -1, -1):
        if lines[idx].strip():
            last_nonblank = idx
            break
    if last_nonblank is not None and last_nonblank in heading_positions:
        orphan_heading = True

    stats = {
        "headings": heading_counts,
        "code_fences": code_fences,
        "tables": tables,
        "images": images,
        "links": links,
    }
    return stats, orphan_heading, heading_counts


def analyze_file(path, max_chars):
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    md_stats, orphan_heading, hc = analyze_markdown(text)
    cjk_chars = len(RE_CJK.findall(text))
    latin_chars = len(RE_LATIN.findall(text))
    chars = len(text)
    empty = text.strip() == ""
    missing_trailing_newline = bool(text) and not text.endswith("\n")
    return {
        "path": str(path),
        "chars": chars,
        "lines": len(text.splitlines()),
        "h1": hc[1],
        "h2": hc[2],
        "h3": hc[3],
        "h4": hc[4],
        "h5": hc[5],
        "h6": hc[6],
        "code_fences": md_stats["code_fences"],
        "tables": md_stats["tables"],
        "images": md_stats["images"],
        "links": md_stats["links"],
        "empty": empty,
        "oversize": chars > max_chars,
        "missing_trailing_newline": missing_trailing_newline,
        "orphan_heading": orphan_heading,
        "unfinished": missing_trailing_newline or orphan_heading,
        "cjk_chars": cjk_chars,
        "latin_chars": latin_chars,
    }


# ---------------------------------------------------------------- 收集文件

def _is_md(path):
    return path.suffix.lower() in MD_EXTS


def collect_paths(directory, files, recursive, include_all):
    """返回 (待分析文件列表, 缺失路径列表)。"""
    found = []
    missing = []

    def add_file(p):
        if p.is_file() and (include_all or _is_md(p)):
            found.append(p)

    def scan_dir(d):
        pattern = "**/*" if recursive else "*"
        for p in sorted(d.glob(pattern)):
            add_file(p)

    if directory:
        d = Path(directory)
        if not d.exists() or not d.is_dir():
            missing.append(str(d))
        else:
            scan_dir(d)

    for raw in files:
        p = Path(raw)
        if not p.exists():
            missing.append(str(p))
        elif p.is_dir():
            scan_dir(p)
        else:
            add_file(p)

    unique = []
    seen = set()
    for p in found:
        key = str(p.resolve())
        if key in seen:
            continue
        seen.add(key)
        unique.append(p)
    return unique, missing


# ---------------------------------------------------------------- 语言猜测

def guess_language(cjk_chars, latin_chars):
    total = cjk_chars + latin_chars
    if total == 0:
        return "unknown"
    cjk_ratio = cjk_chars / total
    latin_ratio = latin_chars / total
    if cjk_ratio >= 0.5:
        return "zh"
    if latin_ratio >= 0.8:
        return "en"
    return "mixed"


def language_stats(cjk_chars, latin_chars):
    total = cjk_chars + latin_chars
    if total == 0:
        cjk_ratio = 0.0
        latin_ratio = 0.0
    else:
        cjk_ratio = round(cjk_chars / total, 4)
        latin_ratio = round(latin_chars / total, 4)
    return {
        "cjk_chars": cjk_chars,
        "latin_chars": latin_chars,
        "cjk_ratio": cjk_ratio,
        "latin_ratio": latin_ratio,
        "guessed": guess_language(cjk_chars, latin_chars),
    }


# ---------------------------------------------------------------- 分块预览

def _find_chunker():
    """定位可选的分块内核（scripts/chunking.py 等），找不到返回 (None, None)。"""
    here = Path(__file__).resolve().parent
    candidates = [
        here / "chunking.py",
        here / "chunk_md.py",
        here / "rag_chunk.py",
        here.parent / "examples" / "rag_ingest.py",
    ]
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                "omdt_corpus_chunker", str(cand))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:
            continue
        for name in ("chunk_markdown", "chunk_text", "chunk_document",
                     "split_markdown", "chunk"):
            func = getattr(mod, name, None)
            if callable(func):
                return func, str(cand)
        for name in dir(mod):
            if "chunk" in name.lower() and not name.startswith("_"):
                func = getattr(mod, name)
                if callable(func):
                    return func, str(cand)
    return None, None


def _call_chunker(func, text, source, max_chars):
    try:
        params = inspect.signature(func).parameters
    except Exception:
        params = {}
    kwargs = {}
    if "source" in params:
        kwargs["source"] = source
    elif "path" in params:
        kwargs["path"] = source
    elif "file" in params:
        kwargs["file"] = source
    if "max_chars" in params:
        kwargs["max_chars"] = max_chars
    elif "chunk_size" in params:
        kwargs["chunk_size"] = max_chars
    elif "max_tokens" in params:
        kwargs["max_tokens"] = max_chars
    return func(text, **kwargs)


def _chunk_text_and_chars(item):
    if isinstance(item, str):
        return item, len(item)
    if isinstance(item, dict):
        t = item.get("text")
        if not isinstance(t, str):
            t = item.get("content")
        if not isinstance(t, str):
            t = ""
        c = item.get("char_count")
        if not isinstance(c, int):
            c = len(t)
        return t, c
    return "", 0


def estimate_tokens(text):
    """粗略 token 估算：CJK 字符按 1 token，拉丁词与数字串各按 1 token。"""
    return (len(RE_CJK.findall(text))
            + len(RE_LATIN_WORD.findall(text))
            + len(RE_NUMBER.findall(text)))


def chunk_preview(records, max_chars, sample_count):
    func, kernel = _find_chunker()
    if func is None:
        return {
            "available": False,
            "reason": "未找到分块内核（scripts/chunking.py 等），已跳过",
        }
    non_empty = [r for r in records if not r["empty"]]
    non_empty.sort(key=lambda r: (-r["chars"], r["path"]))
    sample = non_empty[: max(0, sample_count)]

    total_chunks = 0
    chunk_chars = []
    chunk_tokens = []
    oversize = 0
    per_file = []
    for rec in sample:
        path = Path(rec["path"])
        try:
            text = path.read_bytes().decode("utf-8", errors="replace")
            items = _call_chunker(func, text, str(path), max_chars)
        except Exception as e:
            per_file.append({
                "path": rec["path"],
                "chunks": 0,
                "error": str(e),
            })
            continue
        if not isinstance(items, (list, tuple)):
            items = list(items) if items else []
        file_chunks = 0
        file_avg = 0.0
        file_oversize = 0
        for item in items:
            chunk_text, chars = _chunk_text_and_chars(item)
            tokens = estimate_tokens(chunk_text) if chunk_text else int(round(chars / 4))
            total_chunks += 1
            file_chunks += 1
            chunk_chars.append(chars)
            chunk_tokens.append(tokens)
            if chars > max_chars:
                oversize += 1
                file_oversize += 1
        if file_chunks:
            file_avg = round(sum(chunk_chars[-file_chunks:]) / file_chunks, 2)
        per_file.append({
            "path": rec["path"],
            "chunks": file_chunks,
            "avg_chunk_chars": file_avg,
            "oversize_chunks": file_oversize,
        })

    avg_chars = round(sum(chunk_chars) / total_chunks, 2) if total_chunks else 0.0
    avg_tokens = round(sum(chunk_tokens) / total_chunks, 2) if total_chunks else 0.0
    return {
        "available": True,
        "kernel": kernel,
        "max_chars": max_chars,
        "sampled_files": len(sample),
        "total_chunks": total_chunks,
        "avg_chunk_chars": avg_chars,
        "max_chunk_chars": max(chunk_chars) if chunk_chars else 0,
        "avg_chunk_tokens": avg_tokens,
        "oversize_chunks": oversize,
        "per_file": per_file,
    }


# ---------------------------------------------------------------- 汇总与输出

def build_stats(directory, files, recursive, include_all, max_chars,
                with_chunk_preview=False, chunk_max_chars=DEFAULT_CHUNK_MAX_CHARS,
                chunk_sample=DEFAULT_CHUNK_SAMPLE):
    paths, missing = collect_paths(directory, files, recursive, include_all)
    if missing:
        return None, missing
    records = [analyze_file(p, max_chars) for p in paths]

    chars_list = [r["chars"] for r in records]
    total_chars = sum(chars_list)
    total_lines = sum(r["lines"] for r in records)
    n = len(records)
    if n:
        sorted_chars = sorted(chars_list)
        mid = n // 2
        if n % 2:
            median_chars = sorted_chars[mid]
        else:
            median_chars = (sorted_chars[mid - 1] + sorted_chars[mid]) / 2
        avg_chars = round(total_chars / n, 2)
        max_file_chars = sorted_chars[-1]
    else:
        median_chars = 0
        avg_chars = 0.0
        max_file_chars = 0

    headings = {f"h{k}": sum(r[f"h{k}"] for r in records) for k in range(1, 7)}
    cjk_chars = sum(r["cjk_chars"] for r in records)
    latin_chars = sum(r["latin_chars"] for r in records)

    data = {
        "file_count": n,
        "total_chars": total_chars,
        "total_lines": total_lines,
        "avg_chars": avg_chars,
        "median_chars": median_chars,
        "max_file_chars": max_file_chars,
        "headings": headings,
        "code_fences": sum(r["code_fences"] for r in records),
        "tables": sum(r["tables"] for r in records),
        "images": sum(r["images"] for r in records),
        "links": sum(r["links"] for r in records),
        "empty_files": sum(1 for r in records if r["empty"]),
        "oversize_files": sum(1 for r in records if r["oversize"]),
        "unfinished_files": sum(1 for r in records if r["unfinished"]),
        "missing_trailing_newline_files": sum(
            1 for r in records if r["missing_trailing_newline"]),
        "orphan_heading_files": sum(1 for r in records if r["orphan_heading"]),
        "language": language_stats(cjk_chars, latin_chars),
        "files": records,
    }
    if with_chunk_preview:
        data["chunk_preview"] = chunk_preview(
            records, chunk_max_chars, chunk_sample)
    return data, []


def write_csv(records, dest):
    if dest in ("", "-"):
        writer = csv.DictWriter(sys.stdout, fieldnames=CSV_FIELDS,
                                extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for r in records:
            writer.writerow(r)
        return
    out_path = Path(dest)
    if out_path.parent and not out_path.parent.exists():
        out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS,
                                extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for r in records:
            writer.writerow(r)


def print_stats(data, show_lang=False):
    print("=" * 66)
    print("语料统计（corpus_stats）")
    print("=" * 66)
    print("%-16s %s" % ("文件数", data["file_count"]))
    print("%-16s %s" % ("总字符", data["total_chars"]))
    print("%-16s %s" % ("总行数", data["total_lines"]))
    print("%-16s %s" % ("平均单文件字符", data["avg_chars"]))
    print("%-16s %s" % ("中位单文件字符", data["median_chars"]))
    print("%-16s %s" % ("最大单文件字符", data["max_file_chars"]))
    print()
    print("-- 标题与结构 --")
    print("  h1: %d   h2: %d   h3: %d   h4-h6: %d"
          % (data["headings"]["h1"], data["headings"]["h2"],
             data["headings"]["h3"],
             data["headings"]["h4"] + data["headings"]["h5"]
             + data["headings"]["h6"]))
    print("  代码围栏: %d   表格: %d   图片引用: %d   链接: %d"
          % (data["code_fences"], data["tables"],
             data["images"], data["links"]))
    print()
    print("-- 质量 --")
    print("  空文件: %d   超长单文件: %d   疑似半成品: %d"
          % (data["empty_files"], data["oversize_files"],
             data["unfinished_files"]))
    print("  （缺尾换行 %d / 孤标题 %d）"
          % (data["missing_trailing_newline_files"],
             data["orphan_heading_files"]))
    if show_lang:
        lang = data["language"]
        print()
        print("-- 语言 --")
        print("  中文占比: %.2f%%   英文占比: %.2f%%   猜测: %s"
              % (lang["cjk_ratio"] * 100, lang["latin_ratio"] * 100,
                 lang["guessed"]))
    if data.get("chunk_preview"):
        cp = data["chunk_preview"]
        print()
        print("-- 分块预览 --")
        if not cp.get("available"):
            print("  %s" % cp.get("reason", "不可用"))
        else:
            print("  抽样 %d 个文件 / 共 %d 块 / oversize %d"
                  % (cp["sampled_files"], cp["total_chunks"],
                     cp["oversize_chunks"]))
            print("  平均块字符: %s   最大块字符: %s   平均块 token(估): %s"
                  % (cp["avg_chunk_chars"], cp["max_chunk_chars"],
                     cp["avg_chunk_tokens"]))
    if data["files"]:
        print()
        print("-- 逐文件明细 --")
        print("%-32s %8s %6s %4s %4s %4s %5s %4s %4s %4s"
              % ("路径", "字符", "行数", "h1", "h2", "h3",
                 "围栏", "表格", "图片", "链接"))
        for r in data["files"]:
            name = r["path"]
            if len(name) > 32:
                name = "..." + name[-29:]
            print("%-32s %8d %6d %4d %4d %4d %5d %4d %4d %4d"
                  % (name, r["chars"], r["lines"], r["h1"], r["h2"], r["h3"],
                     r["code_fences"], r["tables"], r["images"], r["links"]))


# ---------------------------------------------------------------- 入口

def build_parser():
    ap = argparse.ArgumentParser(
        description="Markdown 语料总览统计（只读扫描，绝不修改文件）")
    ap.add_argument("files", nargs="*", help="待统计的 md 文件（或目录）列表")
    ap.add_argument("--dir", dest="directory", default=None, help="语料目录")
    ap.add_argument("-r", "--recursive", action="store_true",
                    help="目录模式下递归子目录")
    ap.add_argument("--all", dest="include_all", action="store_true",
                    help="包含非 .md/.markdown 文件（默认忽略）")
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS,
                    help="超长单文件阈值（默认 %d）" % DEFAULT_MAX_CHARS)
    ap.add_argument("--lang", action="store_true",
                    help="人类可读输出额外打印语言占比")
    ap.add_argument("--json", action="store_true", help="输出结构化 JSON")
    ap.add_argument("--csv", nargs="?", const="", default=None, metavar="FILE",
                    help="导出逐文件明细 CSV；省略 FILE 时写到 stdout")
    ap.add_argument("--chunk-preview", action="store_true",
                    help="对抽样文件试分块（仅当分块内核存在时）")
    ap.add_argument("--chunk-max-chars", type=int,
                    default=DEFAULT_CHUNK_MAX_CHARS,
                    help="试分块的目标块字符上限（默认 %d）"
                         % DEFAULT_CHUNK_MAX_CHARS)
    ap.add_argument("--chunk-sample", type=int,
                    default=DEFAULT_CHUNK_SAMPLE,
                    help="试分块抽样文件数（默认 %d）" % DEFAULT_CHUNK_SAMPLE)
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if not args.directory and not args.files:
        ap.error("缺少输入目录或文件（用 --dir DIR 或位置参数传入）")

    data, missing = build_stats(
        args.directory,
        args.files,
        recursive=args.recursive,
        include_all=args.include_all,
        max_chars=args.max_chars,
        with_chunk_preview=args.chunk_preview,
        chunk_max_chars=args.chunk_max_chars,
        chunk_sample=args.chunk_sample,
    )
    if missing:
        for m in missing:
            sys.stderr.write("[错误] 路径不存在：%s\n" % m)
        return 2

    csv_to_stdout = args.csv is not None and args.csv in ("", "-")
    if args.csv is not None:
        write_csv(data["files"], args.csv)
        if not csv_to_stdout and not args.json:
            sys.stderr.write("[已导出] CSV: %s\n" % args.csv)

    if csv_to_stdout:
        return 0
    if args.json:
        sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    else:
        print_stats(data, show_lang=args.lang)
    return 0


if __name__ == "__main__":
    sys.exit(main())
