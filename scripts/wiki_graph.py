# -*- coding: utf-8 -*-
"""Markdown 知识库反链图与 Graphviz DOT 导出（纯标准库，不联网、不修改原文档）。

用法：
  python scripts/wiki_graph.py "知识库目录"
  python scripts/wiki_graph.py "知识库目录" --out out_dir --format both
  python scripts/wiki_graph.py "知识库目录" --format dot --dot graph.dot
  python scripts/wiki_graph.py "知识库目录" --out - --json
  python scripts/wiki_graph.py "知识库目录" --check-anchors --include-external

输出：
  默认写入 <DIR>/_wiki_graph/backlinks.json 与 graph.dot；
  节点 key 为相对 POSIX 路径；backlinks 与 edges 严格自洽。

退出码：
  0 成功（无链接 / 空目录也成功）  1 参数或路径错误
"""
import argparse
import datetime
import fnmatch
import json
import os
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_EXTS = ".md,.markdown"
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*$")
OPEN_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
CLOSE_FENCE_RE = re.compile(r"^\s*([`~]{3,})\s*$")
DEF_RE = re.compile(r"^[ ]{0,3}\[([^\]\n]+)\]:[ \t]*(?:<([^>\n]*)>|(\S+))(?:[ \t]+.*)?$")
HTML_LINK_RE = re.compile(
    r"<(a|img)\b[^>]*?\b(href|src)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.I)
AUTOLINK_RE = re.compile(r"<([A-Za-z][A-Za-z0-9+.\-]*:[^<>\s]+)>")
EXTERNAL_SCHEMES = {
    "http", "https", "ftp", "ftps", "mailto", "tel", "data", "javascript", "ws", "wss",
}


def base_slug(text):
    """GitHub 风格锚点：小写、去标点、空白转连字符，保留中文/字母/数字/-/_。"""
    chars = []
    for ch in text.strip().lower():
        if ch.isspace():
            chars.append("-")
        elif ch.isalnum() or ch in "-_":
            chars.append(ch)
    return "".join(chars)


class Slugger:
    """重复标题追加 -1 / -2 …，与 GitHub 渲染的锚点去重一致。"""

    def __init__(self):
        self._seen = {}

    def slug(self, text):
        base = base_slug(text)
        slug = base
        while slug in self._seen:
            self._seen[base] = self._seen.get(base, 0) + 1
            slug = "%s-%d" % (base, self._seen[base])
        self._seen[slug] = 0
        return slug


def mask_inline_code(line):
    """把行内代码（反引号片段）替换成等长空格，保持列号不变。"""
    chars = list(line)
    i = 0
    n = len(line)
    while i < n:
        if line[i] != "`":
            i += 1
            continue
        j = i
        while j < n and line[j] == "`":
            j += 1
        run = j - i
        k = j
        end = -1
        while k < n:
            if line[k] == "`":
                m = k
                while m < n and line[m] == "`":
                    m += 1
                if m - k == run:
                    end = m
                    break
                k = m
            else:
                k += 1
        if end == -1:
            i = j
            continue
        for idx in range(i, end):
            chars[idx] = " "
        i = end
    return "".join(chars)


def find_matching_bracket(line, start):
    """从 line[start] 的 ``[`` 开始，返回配对的 ``]`` 下标；找不到返回 -1。"""
    depth = 0
    i = start
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def parse_inline_destination(line, open_paren):
    """解析 ``(...)`` 内的目标，返回 (target, next_index_after_close)；失败返回 None。"""
    n = len(line)
    j = open_paren + 1
    while j < n and line[j] in " \t":
        j += 1
    if j < n and line[j] == "<":
        k = line.find(">", j + 1)
        if k == -1:
            return None
        dest = line[j + 1:k]
        j = k + 1
    else:
        start = j
        depth = 0
        while j < n:
            c = line[j]
            if c == "\\" and j + 1 < n:
                j += 2
                continue
            if c == "(":
                depth += 1
                j += 1
                continue
            if c == ")":
                if depth == 0:
                    break
                depth -= 1
                j += 1
                continue
            if c in " \t":
                break
            j += 1
        dest = line[start:j]
    while j < n and line[j] in " \t":
        j += 1
    if j < n and line[j] in "\"'(":
        quote = line[j]
        closer = ")" if quote == "(" else quote
        k = j + 1
        while k < n:
            if line[k] == "\\" and k + 1 < n:
                k += 2
                continue
            if line[k] == closer:
                k += 1
                break
            k += 1
        j = k
        while j < n and line[j] in " \t":
            j += 1
    if j >= n or line[j] != ")":
        k = line.find(")", j)
        if k == -1:
            return None
        j = k
    return dest, j + 1


def parse_bracket_link(line, bracket_idx, defs, is_image):
    """解析从 ``[`` 开始的行内 / 引用式链接，返回 (kind, raw_target, next_index) 或 None。"""
    close = find_matching_bracket(line, bracket_idx)
    if close == -1:
        return None
    text = line[bracket_idx + 1:close]
    n = len(line)
    after = close + 1
    if after < n and line[after] == "(":
        parsed = parse_inline_destination(line, after)
        if parsed is None:
            return None
        dest, next_i = parsed
        if not dest.strip():
            return None
        return ("image" if is_image else "inline"), dest, next_i
    if after < n and line[after] == "[":
        close2 = find_matching_bracket(line, after)
        if close2 != -1:
            ref_id = line[after + 1:close2].strip() or text.strip()
            key = ref_id.lower()
            if key in defs:
                return "reference", defs[key], close2 + 1
            return None
    if not is_image:
        key = text.strip().lower()
        if key and key in defs:
            return "reference", defs[key], close
    return None


def scan_line(line, opts, defs):
    """扫描一行，返回 [(col_1based, kind, raw_target)]。"""
    events = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\":
            i += 2
            continue
        if opts["wikilinks"] and line.startswith("[[", i):
            end = line.find("]]", i + 2)
            if end != -1:
                inner = line[i + 2:end]
                target_part = inner.split("|", 1)[0].strip()
                if target_part:
                    events.append((i + 1, "wikilink", target_part))
                i = end + 2
                continue
        if ch == "!" and i + 1 < n and line[i + 1] == "[":
            parsed = parse_bracket_link(line, i + 1, defs, True)
            if parsed is not None:
                kind, target, next_i = parsed
                events.append((i + 1, kind, target))
                i = next_i
                continue
            i += 1
            continue
        if ch == "[":
            parsed = parse_bracket_link(line, i, defs, False)
            if parsed is not None:
                kind, target, next_i = parsed
                events.append((i + 1, kind, target))
                i = next_i
                continue
            i += 1
            continue
        if ch == "<":
            if opts["html_links"]:
                m = HTML_LINK_RE.match(line, i)
                if m and (
                    (m.group(1).lower() == "a" and m.group(2).lower() == "href")
                    or (m.group(1).lower() == "img" and m.group(2).lower() == "src")
                ):
                    target = m.group(3)
                    if target is None:
                        target = m.group(4)
                    if target is None:
                        target = m.group(5)
                    if target and target.strip():
                        events.append((i + 1, "html", target))
                        i = m.end()
                        continue
            m = AUTOLINK_RE.match(line, i)
            if m:
                events.append((i + 1, "autolink", m.group(1)))
                i = m.end()
                continue
        i += 1
    return events


def read_document(path, opts):
    """读取一篇文档；返回 (lines, headings, defs, active_lines)，非 UTF-8 返回 None。"""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        print("警告：读取失败，已跳过 %s（%s）" % (path, exc), file=sys.stderr)
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        print("警告：非 UTF-8 文档，已跳过：%s" % path, file=sys.stderr)
        return None
    lines = text.splitlines()
    headings = []
    slugger = Slugger()
    defs = {}
    active_lines = []
    fence_char = None
    fence_len = 0
    for idx, line in enumerate(lines):
        if fence_char is not None:
            m = CLOSE_FENCE_RE.match(line)
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len:
                fence_char = None
            if opts["include_code"]:
                active_lines.append((idx + 1, line if opts["include_code"] else mask_inline_code(line)))
            else:
                active_lines.append((idx + 1, None))
            continue
        m = OPEN_FENCE_RE.match(line)
        if m:
            fence_char = m.group(1)[0]
            fence_len = len(m.group(1))
            if opts["include_code"]:
                active_lines.append((idx + 1, line))
            else:
                active_lines.append((idx + 1, None))
            continue
        hm = HEADING_RE.match(line)
        if hm:
            title = re.sub(r"[ \t]+#+[ \t]*$", "", hm.group(2)).strip()
            if title:
                headings.append(slugger.slug(title))
        masked = line if opts["include_code"] else mask_inline_code(line)
        dm = DEF_RE.match(masked)
        if dm:
            ref_id = dm.group(1).strip().lower()
            target = dm.group(2) if dm.group(2) is not None else dm.group(3)
            if ref_id and target is not None:
                defs[ref_id] = target.strip()
            active_lines.append((idx + 1, None))
            continue
        active_lines.append((idx + 1, masked))
    return lines, headings, defs, active_lines


def parse_exts(value):
    raw = (value or "").strip()
    if not raw:
        return None
    exts = []
    for part in raw.split(","):
        ext = part.strip()
        if not ext or not ext.startswith(".") or len(ext) < 2:
            return None
        if any(ch in ext for ch in "/\\:*?\"<>|"):
            return None
        if ext.lower() not in exts:
            exts.append(ext.lower())
    return exts or None


def collect_docs(root, out_rel, exts, recursive, ignores):
    """收集 Markdown 文档，返回按相对 POSIX 路径排序的文件列表 [(rel, Path)]。"""
    results = []

    def rel_is_skipped(rel_posix):
        if any(fnmatch.fnmatch(rel_posix, g) for g in ignores):
            return True
        if out_rel and (rel_posix == out_rel or rel_posix.startswith(out_rel + "/")):
            return True
        return False

    if not recursive:
        for entry in sorted(os.listdir(root), key=lambda s: s):
            full = root / entry
            if not full.is_file():
                continue
            if Path(entry).suffix.lower() not in exts:
                continue
            if rel_is_skipped(entry):
                continue
            results.append((entry, full))
    else:
        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir = Path(dirpath).relative_to(root).as_posix()
            if rel_dir == ".":
                rel_dir = ""
            kept = []
            for d in sorted(dirnames):
                if d == ".git" or d.startswith("_"):
                    continue
                rel_d = posixpath.join(rel_dir, d) if rel_dir else d
                if rel_is_skipped(rel_d):
                    continue
                kept.append(d)
            dirnames[:] = kept
            for fn in sorted(filenames):
                if Path(fn).suffix.lower() not in exts:
                    continue
                rel_f = posixpath.join(rel_dir, fn) if rel_dir else fn
                if rel_is_skipped(rel_f):
                    continue
                results.append((rel_f, Path(dirpath) / fn))
    results.sort(key=lambda item: item[0])
    return results


def build_file_index(root):
    files = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in (".git", "_wiki_graph"))
        for fn in sorted(filenames):
            rel = Path(dirpath, fn).relative_to(root).as_posix()
            files.add(rel)
    return files


def split_anchor(raw_target):
    try:
        parts = urlsplit(raw_target.strip())
    except ValueError:
        return None
    frag = parts.fragment
    anchor = unquote(frag) if frag else None
    return anchor


def resolve_target(root, source_rel, raw_target, file_index):
    """解析目标；返回 (status, resolved, anchor, casefold)。"""
    target = raw_target.strip()
    try:
        parts = urlsplit(target)
    except ValueError:
        return "broken", None, None, False
    frag = parts.fragment
    anchor = unquote(frag) if frag else None
    scheme = parts.scheme.lower()
    if scheme in EXTERNAL_SCHEMES or parts.netloc or (scheme and parts.scheme):
        return "external", None, anchor, False
    path = unquote(parts.path).replace("\\", "/")
    if not path:
        return "ok", source_rel, anchor, False
    src_dir = posixpath.dirname(source_rel)
    if path.startswith("/"):
        joined = path.lstrip("/")
    else:
        joined = posixpath.join(src_dir, path) if src_dir else path
    norm = posixpath.normpath(joined)
    if norm in (".", ""):
        norm = ""
    if norm == ".." or norm.startswith("../"):
        return "broken", None, anchor, False
    base = norm
    candidates = []
    if base:
        candidates.append(base)
        is_dir_hint = path.endswith("/") or (root / base).is_dir()
        if is_dir_hint:
            candidates.append(posixpath.join(base, "README.md"))
            candidates.append(posixpath.join(base, "index.md"))
        elif posixpath.splitext(base)[1] == "":
            candidates.append(base + ".md")
            candidates.append(base + ".markdown")
            candidates.append(posixpath.join(base, "README.md"))
            candidates.append(posixpath.join(base, "index.md"))
    for cand in candidates:
        if cand in file_index:
            return "ok", cand, anchor, False
    lowered = [(cand, cand.lower()) for cand in candidates]
    for cand, low in lowered:
        matches = sorted(f for f in file_index if f.lower() == low)
        if matches:
            return "ok", matches[0], anchor, True
    return "broken", None, anchor, False


def dot_quote(text):
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return '"%s"' % escaped


def render_dot(docs, edges):
    lines = ["digraph wiki_graph {", "  rankdir=LR;"]
    nodes = set(docs)
    for edge in edges:
        if edge["resolved"] is not None:
            nodes.add(edge["resolved"])
    for node in sorted(nodes):
        lines.append("  %s;" % dot_quote(node))
    for edge in edges:
        if edge["status"] in ("broken", "anchor_missing"):
            target = edge["resolved"] if edge["resolved"] is not None else edge["raw_target"]
            lines.append("  %s -> %s [style=dashed, color=red];" % (
                dot_quote(edge["source"]), dot_quote(target)))
        else:
            target = edge["resolved"] if edge["resolved"] is not None else edge["raw_target"]
            lines.append("  %s -> %s;" % (dot_quote(edge["source"]), dot_quote(target)))
    lines.append("}")
    return "\n".join(lines) + "\n"


def analyze(root, out_rel, opts, exts, ignores):
    doc_entries = collect_docs(root, out_rel, exts, opts["recursive"], ignores)
    file_index = build_file_index(root)
    docs = []
    parsed = {}
    for rel, full in doc_entries:
        data = read_document(full, opts)
        if data is None:
            continue
        docs.append(rel)
        parsed[rel] = data
    edges = []
    headings_by_doc = {}
    for rel in docs:
        _lines, headings, defs, active_lines = parsed[rel]
        headings_by_doc[rel] = set(headings)
        for line_no, active in active_lines:
            if active is None:
                continue
            for col, kind, raw_target in scan_line(active, opts, defs):
                status, resolved, anchor, casefold = resolve_target(
                    root, rel, raw_target, file_index)
                if kind == "autolink":
                    status, resolved, anchor, casefold = "external", None, anchor, False
                if status == "external" and not opts["include_external"]:
                    continue
                if status == "ok" and opts["check_anchors"] and anchor:
                    if resolved in headings_by_doc and anchor not in headings_by_doc[resolved]:
                        status = "anchor_missing"
                record = {
                    "source": rel,
                    "line": line_no,
                    "col": col,
                    "kind": kind,
                    "raw_target": raw_target,
                    "anchor": anchor,
                    "resolved": resolved,
                    "status": status,
                }
                if casefold:
                    record["resolved_casefold"] = True
                edges.append(record)
    edges.sort(key=lambda e: (e["source"], e["line"], e["col"]))
    backlinks = {}
    forward = {doc: [] for doc in docs}
    for edge in edges:
        if edge["status"] == "ok" and edge["resolved"] is not None:
            backlinks.setdefault(edge["resolved"], []).append({
                "from": edge["source"],
                "line": edge["line"],
                "kind": edge["kind"],
                "raw_target": edge["raw_target"],
                "anchor": edge["anchor"],
            })
            forward.setdefault(edge["source"], []).append(edge["resolved"])
    for key in backlinks:
        backlinks[key].sort(key=lambda item: (item["from"], item["line"]))
    broken = []
    for edge in edges:
        if edge["status"] in ("broken", "anchor_missing"):
            reason = "anchor_missing" if edge["status"] == "anchor_missing" else "missing"
            broken.append({
                "source": edge["source"],
                "line": edge["line"],
                "raw_target": edge["raw_target"],
                "reason": reason,
            })
    orphans = 0
    for doc in docs:
        has_out = bool(forward.get(doc))
        has_in = bool(backlinks.get(doc))
        if not has_out and not has_in:
            orphans += 1
    summary = {
        "docs": len(docs),
        "links": len(edges),
        "resolved": sum(1 for e in edges if e["status"] == "ok"),
        "broken": sum(1 for e in edges if e["status"] in ("broken", "anchor_missing")),
        "external": sum(1 for e in edges if e["status"] == "external"),
        "orphans": orphans,
        "backlink_edges": sum(len(v) for v in backlinks.values()),
    }
    report = {
        "root": root.resolve().as_posix(),
        "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "docs": len(docs),
        "edges": edges,
        "backlinks": {k: backlinks[k] for k in sorted(backlinks)},
        "forward": {k: forward[k] for k in sorted(forward)},
        "broken": broken,
        "summary": summary,
    }
    return docs, report


def ensure_parent(path):
    parent = Path(path).parent
    if parent and not parent.exists():
        parent.mkdir(parents=True, exist_ok=True)





def build_parser():
    parser = argparse.ArgumentParser(
        prog="wiki_graph",
        description="扫描 Markdown 知识库，导出反链 JSON 与 Graphviz DOT（纯标准库）。",
    )
    parser.add_argument("directory", help="知识库根目录")
    parser.add_argument("--out", default=None, help="输出目录（默认 <DIR>/_wiki_graph；'-' 只向 stdout 输出 JSON）")
    parser.add_argument("--recursive", action=argparse.BooleanOptionalAction, default=True,
                        help="递归扫描子目录（默认开启）")
    parser.add_argument("--ext", default=DEFAULT_EXTS, help="扫描扩展名，逗号分隔（默认 .md,.markdown）")
    parser.add_argument("--ignore", action="append", default=[], help="按相对 POSIX 路径忽略的 glob（可重复）")
    parser.add_argument("--include-code", action="store_true", help="连同围栏代码块与行内代码里的链接一起计入")
    parser.add_argument("--wikilinks", action=argparse.BooleanOptionalAction, default=True,
                        help="解析 [[Page]] wiki 链接（默认开启）")
    parser.add_argument("--html-links", action=argparse.BooleanOptionalAction, default=True,
                        help="解析原始 HTML <a href> / <img src>（默认开启）")
    parser.add_argument("--check-anchors", action="store_true", help="校验链接锚点是否存在于目标标题集合")
    parser.add_argument("--include-external", action="store_true", help="把外部链接也计入 edges")
    parser.add_argument("--format", default="both", help="输出格式：json | dot | both（默认 both）")
    parser.add_argument("--json", action="store_true", help="stdout 输出单行 JSON（人类日志走 stderr）")
    parser.add_argument("-o", dest="json_file", default=None, help="JSON 落盘路径")
    parser.add_argument("--dot", dest="dot_file", default=None, help="DOT 落盘路径")
    return parser


def main(argv=None):
    parser = build_parser()
    ns = parser.parse_args(argv)
    out_arg = ns.out
    raw_dir = ns.directory
    root = Path(raw_dir)
    if not root.exists():
        print("错误：目录不存在：%s" % raw_dir, file=sys.stderr)
        return 1
    if not root.is_dir():
        print("错误：输入路径不是目录：%s" % raw_dir, file=sys.stderr)
        return 1
    try:
        os.listdir(root)
    except OSError as exc:
        print("错误：目录不可读：%s（%s）" % (raw_dir, exc), file=sys.stderr)
        return 1
    if ns.format not in ("json", "dot", "both"):
        print("错误：非法的 --format：%s（可选 json / dot / both）" % ns.format, file=sys.stderr)
        return 1
    exts = parse_exts(ns.ext)
    if exts is None:
        print("错误：非法的 --ext：%s（示例：.md,.markdown）" % ns.ext, file=sys.stderr)
        return 1
    if out_arg is None:
        out_dir = root / "_wiki_graph"
    elif out_arg == "-":
        out_dir = None
    else:
        out_dir = Path(out_arg)
    if out_arg != "-" and out_dir.exists() and out_dir.is_file():
        print("错误：--out 指向已有普通文件：%s" % out_arg, file=sys.stderr)
        return 1
    if ns.json_file is not None:
        jp = Path(ns.json_file)
        if jp.exists() and jp.is_dir():
            print("错误：-o 指向目录：%s" % ns.json_file, file=sys.stderr)
            return 1
    if ns.dot_file is not None:
        dp = Path(ns.dot_file)
        if dp.exists() and dp.is_dir():
            print("错误：--dot 指向目录：%s" % ns.dot_file, file=sys.stderr)
            return 1
    out_rel = None
    if out_dir is not None:
        try:
            out_rel = out_dir.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            out_rel = None
        if out_rel == ".":
            out_rel = None
    opts = {
        "recursive": ns.recursive,
        "include_code": ns.include_code,
        "wikilinks": ns.wikilinks,
        "html_links": ns.html_links,
        "check_anchors": ns.check_anchors,
        "include_external": ns.include_external,
    }
    docs, report = analyze(root.resolve(), out_rel, opts, exts, ns.ignore)
    json_text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    dot_text = render_dot(docs, report["edges"])
    wrote = []
    if out_arg == "-":
        sys.stdout.write(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n")
    else:
        if ns.format in ("json", "both"):
            json_target = Path(ns.json_file) if ns.json_file is not None else out_dir / "backlinks.json"
            ensure_parent(json_target)
            json_target.write_text(json_text, encoding="utf-8")
            wrote.append(str(json_target))
        if ns.format in ("dot", "both"):
            dot_target = Path(ns.dot_file) if ns.dot_file is not None else out_dir / "graph.dot"
            ensure_parent(dot_target)
            dot_target.write_text(dot_text, encoding="utf-8")
            wrote.append(str(dot_target))
    if ns.json and out_arg != "-":
        sys.stdout.write(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n")
    summary = report["summary"]
    human = "文档 %d 篇，链接 %d 条（已解析 %d，损坏 %d，外部 %d，孤立 %d）" % (
        summary["docs"], summary["links"], summary["resolved"],
        summary["broken"], summary["external"], summary["orphans"])
    if out_arg == "-" or ns.json:
        print(human, file=sys.stderr)
    else:
        print(human)
        for path in wrote:
            print("已写入：%s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
