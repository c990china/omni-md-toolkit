# -*- coding: utf-8 -*-
"""本地 Markdown 全文检索（纯标准库，不依赖任何外部搜索引擎）。

用法：
  python scripts/search_md.py --dir "语料目录" --recursive "关键词"
  python scripts/search_md.py --dir "语料目录" -r --regex "h[123]\\s"
  python scripts/search_md.py a.md b.md --word "TODO" --case
  python scripts/search_md.py --dir "语料目录" -r "关键词" --json --max-results 20
  python scripts/search_md.py --dir "语料目录" -r "关键词" --count
  python scripts/search_md.py --dir "语料目录" -r "关键词" --files

匹配：
  默认大小写不敏感子串；--regex 使用 re.search；--case 区分大小写；
  --word 仅匹配整词（前后不是单词字符）。

输出：
  每命中一行 `文件:行号: 行文本`；--json 输出结构化数组
  （每项 file / line_no / line / text）；--snippet N 每文件最多 N 条；
  --max-results N 全局上限。--count 只输出命中数，--files 只列出命中文件。

退出码：
  0 有命中或无命中（无命中打印「未找到」）  1 参数/路径/正则等错误
"""
import argparse
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_MAX_FILE = 5 * 1024 * 1024
BINARY_PROBE = 8192


def build_matcher(query, use_regex, case_sensitive, word):
    if use_regex:
        pattern = query
        if word:
            pattern = r"(?<!\w)(?:" + pattern + r")(?!\w)"
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            rx = re.compile(pattern, flags)
        except re.error as exc:
            raise ValueError("正则表达式无效：%s" % exc)
        return rx
    escaped = re.escape(query)
    if word:
        escaped = r"(?<!\w)" + escaped + r"(?!\w)"
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(escaped, flags)


def is_binary(data):
    return b"\x00" in data[:BINARY_PROBE]


def iter_targets(files, directory, recursive):
    if directory:
        if not os.path.isdir(directory):
            raise FileNotFoundError("目录不存在：%s" % directory)
        result = []
        if recursive:
            for root, dirs, names in os.walk(directory):
                dirs.sort()
                for name in sorted(names):
                    if name.lower().endswith(".md"):
                        result.append(os.path.join(root, name))
        else:
            for name in sorted(os.listdir(directory)):
                full = os.path.join(directory, name)
                if os.path.isfile(full) and name.lower().endswith(".md"):
                    result.append(full)
        return result
    result = []
    for path in files:
        if not os.path.isfile(path):
            raise FileNotFoundError("文件不存在：%s" % path)
        result.append(path)
    return result


def search_file(path, rx, max_file):
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        print("读取失败：%s（%s）" % (path, exc), file=sys.stderr)
        return []
    if size > max_file:
        return []
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        print("读取失败：%s（%s）" % (path, exc), file=sys.stderr)
        return []
    if is_binary(raw):
        return []
    text = raw.decode("utf-8", errors="replace")
    hits = []
    for idx, line in enumerate(text.splitlines(), start=1):
        if rx.search(line):
            hits.append({"file": path, "line_no": idx, "line": line, "text": line})
    return hits


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="search_md.py",
        description="本地 Markdown 全文检索（纯标准库）。",
    )
    parser.add_argument("paths", nargs="*", help="待检索的文件列表")
    parser.add_argument("--dir", help="待检索目录（扫描 .md 文件）")
    parser.add_argument("-r", "--recursive", action="store_true", help="递归子目录")
    parser.add_argument("query", nargs="?", help="检索词（放在末尾）")
    parser.add_argument("--regex", action="store_true", help="按正则匹配（re.search）")
    parser.add_argument("--case", action="store_true", help="区分大小写")
    parser.add_argument("--word", action="store_true", help="整词匹配")
    parser.add_argument("--json", action="store_true", help="输出 JSON 数组")
    parser.add_argument("--snippet", type=int, default=0, help="每个文件最多显示 N 条（0 不限）")
    parser.add_argument("--max-results", type=int, default=0, help="全局最多显示 N 条（0 不限）")
    parser.add_argument("--count", action="store_true", help="只统计命中总数")
    parser.add_argument("--files", action="store_true", help="只列出命中文件")
    parser.add_argument("--max-file", type=int, default=DEFAULT_MAX_FILE,
                        help="跳过超过该字节数的文件（默认 5MB）")
    args = parser.parse_args(argv)

    query = args.query
    if query is None and args.paths:
        query = args.paths.pop()
    if not query:
        print("错误：未提供检索词。", file=sys.stderr)
        return 1
    if not args.dir and not args.paths:
        print("错误：请用 --dir 指定目录或在命令行给出文件列表。", file=sys.stderr)
        return 1

    try:
        rx = build_matcher(query, args.regex, args.case, args.word)
    except ValueError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 1

    try:
        targets = iter_targets(args.paths, args.dir, args.recursive)
    except FileNotFoundError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 1

    hits = []
    for path in targets:
        file_hits = search_file(path, rx, args.max_file)
        if args.snippet > 0:
            file_hits = file_hits[:args.snippet]
        hits.extend(file_hits)
        if args.max_results > 0 and len(hits) >= args.max_results:
            hits = hits[:args.max_results]
            break

    if args.json:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
    elif args.count:
        files_hit = len({h["file"] for h in hits})
        print("命中 %d 处，涉及 %d 个文件" % (len(hits), files_hit))
    elif args.files:
        for path in sorted({h["file"] for h in hits}):
            print(path)
    elif not hits:
        print("未找到：%s" % query)
    else:
        for h in hits:
            print("%s:%d: %s" % (h["file"], h["line_no"], h["text"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
