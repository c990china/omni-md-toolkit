# -*- coding: utf-8 -*-
"""比较两个 Markdown 文件的结构差异。

解析为结构树：标题（层级 + 文本）、段落、代码块（语言 + 内容哈希）、
表格（表头 + 行数）、列表项、链接 / 图片 URL 集合，输出新增 / 删除 / 移动的
标题、文本改动摘要、代码块增删改、表格列 / 行变化、链接增删。纯标准库实现，
逐行流式读取，围栏代码块内的 ``#`` 不算标题。

用法：
  python scripts/md_diff.py old.md new.md
  python scripts/md_diff.py old.md new.md --json
  python scripts/md_diff.py old.md new.md --summary --exit-code
  python scripts/md_diff.py old.md new.md --ignore-whitespace
"""
import argparse
import difflib
import hashlib
import json
import re
import sys
from collections import Counter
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
OPEN_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})[ \t]*(.*?)\s*$")
CLOSE_FENCE_RE = re.compile(r"^\s*([`~]{3,})[ \t]*$")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])[ \t]+(.*?)\s*$")
TABLE_DELIM_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-*:?\s*\|?\s*$")
LINK_RE = re.compile(r"!?\[[^\]]*\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
REF_LINK_RE = re.compile(r"^\[[^\]]+\]:\s*(\S+)")
WS_RE = re.compile(r"\s+")


def norm(text, ignore_ws):
    if ignore_ws:
        return WS_RE.sub(" ", text).strip()
    return text.strip()


def split_row(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def is_table_delimiter(line):
    return "|" in line and "-" in line and TABLE_DELIM_RE.match(line) is not None


def parse_lines(lines, ignore_ws=False):
    """逐行解析 Markdown 结构；lines 为可迭代字符串（逐行流式读取）。"""
    headings = []
    paragraphs = []
    lists = []
    code_blocks = []
    tables = []
    links = set()

    it = iter(lines)
    lookahead = []
    para_buf = []

    def read():
        if lookahead:
            return lookahead.pop(0)
        return next(it, None)

    def unread(line):
        lookahead.insert(0, line)

    def flush_para():
        if para_buf:
            text = " ".join(s.strip() for s in para_buf)
            paragraphs.append(norm(text, ignore_ws))
            para_buf.clear()

    fence_char = None
    fence_len = 0
    fence_lang = ""
    fence_lines = []

    line = read()
    while line is not None:
        if fence_char is not None:
            m = CLOSE_FENCE_RE.match(line)
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len:
                content = "\n".join(fence_lines)
                if ignore_ws:
                    content = WS_RE.sub(" ", content).strip()
                digest = hashlib.sha1(content.encode("utf-8")).hexdigest()
                code_blocks.append({"language": fence_lang, "hash": digest})
                fence_char = None
                fence_len = 0
                fence_lang = ""
                fence_lines = []
            else:
                fence_lines.append(line.rstrip("\r\n"))
            line = read()
            continue

        m = OPEN_FENCE_RE.match(line)
        if m:
            flush_para()
            fence_char = m.group(1)[0]
            fence_len = len(m.group(1))
            info = m.group(2).strip()
            fence_lang = info.split()[0] if info else ""
            fence_lines = []
            line = read()
            continue

        m = HEADING_RE.match(line)
        if m:
            flush_para()
            title = re.sub(r"[ \t]+#+[ \t]*$", "", m.group(2)).strip()
            if title:
                headings.append((len(m.group(1)), norm(title, ignore_ws)))
            line = read()
            continue

        if line.strip() and "|" in line:
            peek = read()
            if peek is not None and is_table_delimiter(peek):
                flush_para()
                header = [norm(c, ignore_ws) for c in split_row(line)]
                rows = 0
                while True:
                    nxt = read()
                    if nxt is None:
                        break
                    if not nxt.strip():
                        break
                    if "|" not in nxt:
                        unread(nxt)
                        break
                    rows += 1
                tables.append({"header": header, "rows": rows})
                line = read()
                continue
            if peek is not None:
                unread(peek)

        if not line.strip():
            flush_para()
            line = read()
            continue

        m = LIST_RE.match(line)
        if m:
            flush_para()
            item = norm(m.group(1), ignore_ws)
            if item:
                lists.append(item)
            line = read()
            continue

        for url in LINK_RE.findall(line):
            links.add(url)
        rm = REF_LINK_RE.match(line)
        if rm:
            links.add(rm.group(1))
        para_buf.append(line.rstrip("\r\n"))
        line = read()

    if fence_char is not None:
        content = "\n".join(fence_lines)
        if ignore_ws:
            content = WS_RE.sub(" ", content).strip()
        digest = hashlib.sha1(content.encode("utf-8")).hexdigest()
        code_blocks.append({"language": fence_lang, "hash": digest})
    flush_para()

    return {
        "headings": headings,
        "paragraphs": paragraphs,
        "lists": lists,
        "code": code_blocks,
        "tables": tables,
        "links": links,
    }


def parse_file(path, ignore_ws=False):
    """流式读取并解析文件；文件缺失或不可读时返回 (None, 错误信息)。"""
    p = Path(path)
    if not p.exists():
        return None, "找不到输入文件：%s" % path
    if not p.is_file():
        return None, "输入路径不是文件：%s" % path
    try:
        with p.open("r", encoding="utf-8-sig", errors="replace") as fh:
            return parse_lines(fh, ignore_ws=ignore_ws), None
    except OSError as exc:
        return None, "读取文件失败：%s（%s）" % (path, exc)


def _tokenize_headings(headings):
    seen = Counter()
    out = []
    for level, title in headings:
        key = (level, title)
        seen[key] += 1
        out.append((level, title, seen[key]))
    return out


def diff_headings(old, new):
    old_toks = _tokenize_headings(old)
    new_toks = _tokenize_headings(new)
    old_set = set(old_toks)
    new_set = set(new_toks)

    added = [(_l, _t) for _l, _t, _n in new_toks if (_l, _t, _n) not in old_set]
    removed = [(_l, _t) for _l, _t, _n in old_toks if (_l, _t, _n) not in new_set]

    common_old = [t for t in old_toks if t in new_set]
    common_new = [t for t in new_toks if t in old_set]
    matched = set()
    if common_old and common_new:
        sm = difflib.SequenceMatcher(None, common_old, common_new, autojunk=False)
        for block in sm.get_matching_blocks():
            for i in range(block.b, block.b + block.size):
                matched.add(common_new[i])
    moved = [(_l, _t) for _l, _t, _n in common_new if (_l, _t, _n) not in matched]

    return {
        "added": [{"level": lv, "text": tx} for lv, tx in added],
        "removed": [{"level": lv, "text": tx} for lv, tx in removed],
        "moved": [{"level": lv, "text": tx} for lv, tx in moved],
    }


def _diff_sequence(old_items, new_items):
    added = removed = modified = 0
    sm = difflib.SequenceMatcher(None, old_items, new_items, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        else:
            pairs = min(i2 - i1, j2 - j1)
            modified += pairs
            if (j2 - j1) > pairs:
                added += (j2 - j1) - pairs
            if (i2 - i1) > pairs:
                removed += (i2 - i1) - pairs
    return {"added": added, "removed": removed, "modified": modified}


def diff_code(old, new):
    old_keys = [(c["language"], c["hash"]) for c in old]
    new_keys = [(c["language"], c["hash"]) for c in new]
    added = []
    removed = []
    modified = []
    sm = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            for lang, h in new_keys[j1:j2]:
                added.append({"language": lang, "hash": h})
        elif tag == "delete":
            for lang, h in old_keys[i1:i2]:
                removed.append({"language": lang, "hash": h})
        else:
            old_slice = old_keys[i1:i2]
            new_slice = new_keys[j1:j2]
            used = [False] * len(old_slice)
            for nl, nh in new_slice:
                match_idx = -1
                for idx, (ol, _oh) in enumerate(old_slice):
                    if not used[idx] and ol == nl:
                        match_idx = idx
                        break
                if match_idx >= 0:
                    used[match_idx] = True
                    ol, oh = old_slice[match_idx]
                    modified.append({
                        "language": nl,
                        "from_language": ol,
                        "from_hash": oh,
                        "to_hash": nh,
                    })
                else:
                    added.append({"language": nl, "hash": nh})
            for idx, (ol, oh) in enumerate(old_slice):
                if not used[idx]:
                    removed.append({"language": ol, "hash": oh})
    return {"added": added, "removed": removed, "modified": modified}


def diff_tables(old, new):
    added = []
    removed = []
    modified = []
    common = min(len(old), len(new))
    for idx in range(common):
        o, n = old[idx], new[idx]
        colspan, colremoved, reordered = [], [], False
        if o["header"] != n["header"]:
            for col in n["header"]:
                if col not in o["header"]:
                    colspan.append(col)
            for col in o["header"]:
                if col not in n["header"]:
                    colremoved.append(col)
            common_o = [c for c in o["header"] if c in n["header"]]
            common_n = [c for c in n["header"] if c in o["header"]]
            reordered = common_o != common_n
            modified.append({
                "index": idx,
                "columns": {
                    "added": colspan,
                    "removed": colremoved,
                    "reordered": reordered,
                },
                "rows": {
                    "from": o["rows"],
                    "to": n["rows"],
                    "delta": n["rows"] - o["rows"],
                },
            })
        elif o["rows"] != n["rows"]:
            modified.append({
                "index": idx,
                "columns": {"added": [], "removed": [], "reordered": False},
                "rows": {
                    "from": o["rows"],
                    "to": n["rows"],
                    "delta": n["rows"] - o["rows"],
                },
            })
    for t in new[common:]:
        added.append({"header": t["header"], "rows": t["rows"]})
    for t in old[common:]:
        removed.append({"header": t["header"], "rows": t["rows"]})
    return {"added": added, "removed": removed, "modified": modified}


def diff_structures(old, new):
    old_links = old["links"]
    new_links = new["links"]
    return {
        "headings": diff_headings(old["headings"], new["headings"]),
        "text": {
            "paragraphs": _diff_sequence(old["paragraphs"], new["paragraphs"]),
            "lists": _diff_sequence(old["lists"], new["lists"]),
        },
        "code": diff_code(old["code"], new["code"]),
        "tables": diff_tables(old["tables"], new["tables"]),
        "links": {
            "added": sorted(new_links - old_links),
            "removed": sorted(old_links - new_links),
        },
    }


def has_changes(d):
    h = d["headings"]
    if h["added"] or h["removed"] or h["moved"]:
        return True
    for key in ("paragraphs", "lists"):
        t = d["text"][key]
        if t["added"] or t["removed"] or t["modified"]:
            return True
    c = d["code"]
    if c["added"] or c["removed"] or c["modified"]:
        return True
    tb = d["tables"]
    if tb["added"] or tb["removed"] or tb["modified"]:
        return True
    if d["links"]["added"] or d["links"]["removed"]:
        return True
    return False


def summary_counts(d):
    h = d["headings"]
    c = d["code"]
    tb = d["tables"]
    p = d["text"]["paragraphs"]
    ls = d["text"]["lists"]
    return (
        "标题 +%d -%d ~%d | 段落 +%d -%d ~%d | 列表项 +%d -%d ~%d | "
        "代码块 +%d -%d ~%d | 表格 +%d -%d ~%d | 链接 +%d -%d"
        % (
            len(h["added"]), len(h["removed"]), len(h["moved"]),
            p["added"], p["removed"], p["modified"],
            ls["added"], ls["removed"], ls["modified"],
            len(c["added"]), len(c["removed"]), len(c["modified"]),
            len(tb["added"]), len(tb["removed"]), len(tb["modified"]),
            len(d["links"]["added"]), len(d["links"]["removed"]),
        )
    )


def _heading_line(item):
    return "%s %s" % ("#" * item["level"], item["text"])


def format_report(d):
    if not has_changes(d):
        return "无结构差异"
    lines = ["Markdown 结构差异", "================"]
    h = d["headings"]
    lines.append("标题：新增 %d，删除 %d，移动 %d" % (
        len(h["added"]), len(h["removed"]), len(h["moved"])))
    for item in h["added"]:
        lines.append("  + " + _heading_line(item))
    for item in h["removed"]:
        lines.append("  - " + _heading_line(item))
    for item in h["moved"]:
        lines.append("  ~ " + _heading_line(item))

    p = d["text"]["paragraphs"]
    ls = d["text"]["lists"]
    lines.append("文本：段落 +%d -%d ~%d；列表项 +%d -%d ~%d" % (
        p["added"], p["removed"], p["modified"],
        ls["added"], ls["removed"], ls["modified"]))

    c = d["code"]
    lines.append("代码块：新增 %d，删除 %d，修改 %d" % (
        len(c["added"]), len(c["removed"]), len(c["modified"])))
    for item in c["added"]:
        lines.append("  + %s (#%s)" % (item["language"] or "(无语言)", item["hash"][:8]))
    for item in c["removed"]:
        lines.append("  - %s (#%s)" % (item["language"] or "(无语言)", item["hash"][:8]))
    for item in c["modified"]:
        lines.append("  ~ %s (#%s → #%s)" % (
            item["language"] or "(无语言)", item["from_hash"][:8], item["to_hash"][:8]))

    tb = d["tables"]
    lines.append("表格：新增 %d，删除 %d，修改 %d" % (
        len(tb["added"]), len(tb["removed"]), len(tb["modified"])))
    for item in tb["added"]:
        lines.append("  + 表格 (%d 列 / %d 行)" % (len(item["header"]), item["rows"]))
    for item in tb["removed"]:
        lines.append("  - 表格 (%d 列 / %d 行)" % (len(item["header"]), item["rows"]))
    for item in tb["modified"]:
        cols = item["columns"]
        col_parts = []
        if cols["added"]:
            col_parts.append("列 +%s" % ", ".join(cols["added"]))
        if cols["removed"]:
            col_parts.append("列 -%s" % ", ".join(cols["removed"]))
        if cols["reordered"]:
            col_parts.append("列顺序变化")
        rows = item["rows"]
        if rows["from"] != rows["to"]:
            col_parts.append("行 %d → %d" % (rows["from"], rows["to"]))
        lines.append("  ~ 表格 %d：%s" % (item["index"] + 1, "；".join(col_parts)))

    lines.append("链接：新增 %d，删除 %d" % (
        len(d["links"]["added"]), len(d["links"]["removed"])))
    for url in d["links"]["added"]:
        lines.append("  + " + url)
    for url in d["links"]["removed"]:
        lines.append("  - " + url)
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="md_diff",
        description="比较两个 Markdown 文件的结构差异（标题 / 文本 / 代码块 / 表格 / 链接）。",
    )
    parser.add_argument("old", help="旧版 Markdown 文件")
    parser.add_argument("new", help="新版 Markdown 文件")
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON")
    parser.add_argument("--summary", action="store_true", help="只打印统计行")
    parser.add_argument("--exit-code", action="store_true",
                        help="存在差异时退出码 1（默认 0）")
    parser.add_argument("--ignore-whitespace", action="store_true",
                        help="比较时忽略空白差异")
    args = parser.parse_args(argv)

    old, err = parse_file(args.old, ignore_ws=args.ignore_whitespace)
    if err:
        print("错误：%s" % err, file=sys.stderr)
        return 1
    new, err = parse_file(args.new, ignore_ws=args.ignore_whitespace)
    if err:
        print("错误：%s" % err, file=sys.stderr)
        return 1

    diff = diff_structures(old, new)
    changed = has_changes(diff)

    if args.json:
        print(json.dumps(diff, ensure_ascii=False, indent=2))
    elif args.summary:
        print(summary_counts(diff))
    else:
        print(format_report(diff))

    if args.exit_code and changed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
