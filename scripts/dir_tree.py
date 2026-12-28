# -*- coding: utf-8 -*-
"""目录树与文件清单生成器（只读扫描，纯标准库）。

扫描任意目录，输出可视化目录树（``├──`` / ``└──`` / ``│``）与逐文件清单
（大小、修改时间、扩展名、可选 sha256），支持文本 / JSON / CSV 导出。
只做文件系统层面的目录树与体量统计，不解析 Markdown 正文、不修改被扫描目录。

用法：
  python scripts/dir_tree.py ./docs
  python scripts/dir_tree.py ./docs --depth 2 --show-size --show-mtime
  python scripts/dir_tree.py ./docs --format json -o tree.json --csv list.csv
  python scripts/dir_tree.py ./docs --ext .md,.markdown --ignore "*.tmp" --sha256
"""
import argparse
import csv
import fnmatch
import hashlib
import io
import json
import os
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

DEFAULT_IGNORES = (".git", "__pycache__", ".pytest_cache", ".ruff_cache", "*.egg-info")
HASH_CHUNK = 65536


def warn(message):
    sys.stderr.write("[警告] %s\n" % message)


class Entry:
    """扫描结果中的一个文件或目录节点。"""

    def __init__(self, rel_path, name, kind, depth, size, mtime, mtime_ts, sha256):
        self.path = rel_path
        self.name = name
        self.type = kind
        self.depth = depth
        self.bytes = size
        self.mtime = mtime
        self.mtime_ts = mtime_ts
        self.sha256 = sha256
        self.children = []


def parse_rule(pattern, negate=False):
    """把一条忽略规则解析为 (pattern, negate, dir_only, anchored)。"""
    raw = pattern.strip()
    anchored = raw.startswith("/")
    if anchored:
        raw = raw[1:]
    dir_only = raw.endswith("/")
    if dir_only:
        raw = raw.rstrip("/")
    if raw.startswith("./"):
        raw = raw[2:]
    return (raw, negate, dir_only, anchored)


class IgnoreMatcher:
    """按顺序求值的忽略规则；后匹配的规则（含 ! 取反）覆盖先前的判定。"""

    def __init__(self, rules):
        self._rules = list(rules)

    def ignored(self, rel_path, name, is_dir):
        result = False
        for pattern, negate, dir_only, anchored in self._rules:
            if not pattern:
                continue
            if dir_only and not is_dir:
                continue
            matched = fnmatch.fnmatchcase(rel_path, pattern)
            if not matched and not anchored:
                matched = fnmatch.fnmatchcase(name, pattern)
                if not matched:
                    for segment in rel_path.split("/"):
                        if fnmatch.fnmatchcase(segment, pattern):
                            matched = True
                            break
            if matched:
                result = not negate
        return result


def load_ignore_file(path):
    """读取 .gitignore 风格子集：空行 / # 注释跳过，! 开头取反。"""
    p = Path(path)
    if not p.exists():
        raise ValueError("忽略规则文件不存在：%s" % path)
    if p.is_dir():
        raise ValueError("忽略规则路径是目录：%s" % path)
    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("忽略规则文件不是合法 UTF-8：%s（%s）" % (path, exc))
    except OSError as exc:
        raise ValueError("无法读取忽略规则文件：%s（%s）" % (path, exc))
    rules = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        if negate:
            line = line[1:].strip()
            if not line:
                continue
        rules.append(parse_rule(line, negate=negate))
    return rules


def parse_exts(value):
    """解析 --ext（大小写不敏感，自动补前导点）；空值返回 None（不过滤）。"""
    if value is None:
        return None
    exts = set()
    for item in value.split(","):
        item = item.strip().lower()
        if not item:
            continue
        if not item.startswith("."):
            item = "." + item
        exts.add(item)
    return exts or None


def sha256_file(path, warn_fn=warn):
    """读取文件内容计算 sha256；读取失败记警告并返回 None。"""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(HASH_CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError as exc:
        warn_fn("无法读取文件 %s：%s" % (path, exc))
        return None
    return digest.hexdigest()


def sort_key(node, sort_mode):
    if sort_mode == "size":
        primary = node.bytes if node.type == "file" else 0
    elif sort_mode == "mtime":
        primary = node.mtime_ts
    else:
        primary = node.name.casefold()
    return (primary, node.path)


def scan_tree(root_path, options, matcher, warn_fn=warn):
    """扫描目录，返回根下第一层的树节点列表（每个节点含 children）。"""
    ext_filter = parse_exts(options.ext)
    try:
        root_ancestors = {root_path.resolve()}
    except OSError:
        root_ancestors = set()

    def walk(dir_path, rel_prefix, depth, ancestors):
        try:
            with os.scandir(dir_path) as it:
                scanned = list(it)
        except OSError as exc:
            warn_fn("无法读取目录 %s：%s" % (rel_prefix or ".", exc))
            return []
        nodes = []
        for de in scanned:
            name = de.name
            if not options.hidden and name.startswith("."):
                continue
            rel = name if not rel_prefix else rel_prefix + "/" + name
            try:
                is_link = de.is_symlink()
            except OSError as exc:
                warn_fn("无法读取条目 %s：%s" % (rel, exc))
                continue
            resolved = None
            if is_link:
                if options.follow_symlinks:
                    try:
                        resolved = Path(de.path).resolve()
                    except OSError as exc:
                        warn_fn("无法解析符号链接 %s：%s" % (rel, exc))
                        continue
                    if not resolved.exists():
                        warn_fn("符号链接目标不存在，跳过：%s" % rel)
                        continue
                    is_dir = resolved.is_dir()
                else:
                    is_dir = False
            else:
                try:
                    is_dir = de.is_dir(follow_symlinks=False)
                except OSError as exc:
                    warn_fn("无法读取条目 %s：%s" % (rel, exc))
                    continue
            if matcher.ignored(rel, name, is_dir):
                continue
            if not is_dir and ext_filter is not None:
                if Path(name).suffix.lower() not in ext_filter:
                    continue
            try:
                if is_link and not options.follow_symlinks:
                    st = de.stat(follow_symlinks=False)
                else:
                    st = de.stat(follow_symlinks=is_link)
            except OSError as exc:
                warn_fn("无法读取条目信息 %s：%s" % (rel, exc))
                continue
            size = 0 if is_dir else st.st_size
            mtime_ts = st.st_mtime
            mtime = datetime.fromtimestamp(mtime_ts).strftime("%Y-%m-%d")
            sha = None
            if not is_dir and options.sha256 and not (is_link and not options.follow_symlinks):
                sha = sha256_file(Path(de.path), warn_fn)
                if sha is None:
                    continue
            node = Entry(rel, name, "dir" if is_dir else "file",
                         depth + 1, size, mtime, mtime_ts, sha)
            if is_dir and options.follow_symlinks and resolved in ancestors:
                warn_fn("检测到符号链接环，跳过目录：%s" % rel)
                continue
            nodes.append((node, de, is_dir, resolved))
        nodes.sort(key=lambda item: sort_key(item[0], options.sort))
        result = []
        for node, de, is_dir, resolved in nodes:
            if is_dir and (options.depth == 0 or node.depth < options.depth):
                if resolved is None:
                    try:
                        resolved = Path(de.path).resolve()
                    except OSError:
                        resolved = Path(de.path)
                node.children = walk(de.path, node.path, node.depth, ancestors | {resolved})
            result.append(node)
        return result

    return walk(root_path, "", 0, root_ancestors)


def flatten_nodes(nodes, out):
    for node in nodes:
        out.append(node)
        flatten_nodes(node.children, out)
    return out


def human_size(num_bytes):
    if num_bytes < 1024:
        return "%d B" % num_bytes
    value = float(num_bytes)
    units = ("KB", "MB", "GB", "TB")
    for idx, unit in enumerate(units):
        value /= 1024.0
        if value < 1024.0 or idx == len(units) - 1:
            return "%.1f %s" % (value, unit)
    return "%d B" % num_bytes


def format_annotations(node, show_size, show_mtime):
    if node.type != "file":
        return ""
    parts = []
    if show_size:
        parts.append("(%s)" % human_size(node.bytes))
    if show_mtime:
        parts.append(node.mtime)
    return (" " + " ".join(parts)) if parts else ""


def render_tree(root_name, root_nodes, entries, options):
    """渲染目录树文本行（不含尾部汇总块）。"""
    lines = [root_name + "/"]
    if options.files_only:
        files = [e for e in entries if e.type == "file"]
        for idx, node in enumerate(files):
            last = idx == len(files) - 1
            conn = "└── " if last else "├── "
            label = node.path + format_annotations(node, options.show_size, options.show_mtime)
            lines.append(conn + label)
        return lines

    def walk(children, prefix):
        if options.dirs_only:
            children = [c for c in children if c.type == "dir"]
        for idx, node in enumerate(children):
            last = idx == len(children) - 1
            conn = "└── " if last else "├── "
            label = node.name + ("/" if node.type == "dir" else "")
            label += format_annotations(node, options.show_size, options.show_mtime)
            lines.append(prefix + conn + label)
            if node.type == "dir":
                walk(node.children, prefix + ("    " if last else "│   "))

    walk(root_nodes, "")
    return lines


def summarize(entries, top_n):
    dirs = 0
    files = []
    for entry in entries:
        if entry.type == "dir":
            dirs += 1
        else:
            files.append(entry)
    total_bytes = sum(e.bytes for e in files)
    by_ext = {}
    for entry in files:
        ext = Path(entry.name).suffix.lower()
        bucket = by_ext.get(ext)
        if bucket is None:
            bucket = {"files": 0, "bytes": 0}
            by_ext[ext] = bucket
        bucket["files"] += 1
        bucket["bytes"] += entry.bytes
    ordered_by_ext = {key: by_ext[key] for key in sorted(by_ext)}
    largest_files = sorted(files, key=lambda e: (-e.bytes, e.path))
    if top_n > 0:
        largest_files = largest_files[:top_n]
    else:
        largest_files = []
    largest = [{"path": e.path, "bytes": e.bytes} for e in largest_files]
    summary = {
        "dirs": dirs,
        "files": len(files),
        "total_bytes": total_bytes,
        "by_ext": ordered_by_ext,
        "largest": largest,
    }
    return summary, files


def render_report(summary, files, top_n):
    lines = [
        "汇总:",
        "  目录数: %d" % summary["dirs"],
        "  文件数: %d" % summary["files"],
        "  总字节: %d (%s)" % (summary["total_bytes"], human_size(summary["total_bytes"])),
        "  扩展名命中文件: %d" % len(files),
    ]
    ext_items = sorted(summary["by_ext"].items(), key=lambda kv: (-kv[1]["bytes"], kv[0]))
    if top_n > 0:
        ext_items = ext_items[:top_n]
    else:
        ext_items = []
    lines.append("  按扩展名体量 Top %d:" % top_n)
    if ext_items:
        for ext, bucket in ext_items:
            label = ext if ext else "(无扩展名)"
            lines.append("    %s: %d 个文件, %s" % (
                label, bucket["files"], human_size(bucket["bytes"])))
    else:
        lines.append("    (无)")
    lines.append("  最大文件 Top %d:" % top_n)
    if summary["largest"]:
        for item in summary["largest"]:
            lines.append("    %s: %s" % (item["path"], human_size(item["bytes"])))
    else:
        lines.append("    (无)")
    return lines


def build_json(root_path, summary, entries):
    payload = {
        "root": str(root_path),
        "summary": summary,
        "entries": [
            {
                "path": e.path,
                "type": e.type,
                "depth": e.depth,
                "bytes": e.bytes,
                "mtime": e.mtime,
                "sha256": e.sha256,
            }
            for e in entries
        ],
    }
    return json.dumps(payload, ensure_ascii=False) + "\n"


def build_csv(entries):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["path", "ext", "bytes", "mtime", "sha256"])
    for entry in entries:
        if entry.type != "file":
            continue
        writer.writerow([
            entry.path,
            Path(entry.name).suffix.lower(),
            entry.bytes,
            entry.mtime,
            entry.sha256 or "",
        ])
    return buf.getvalue()


def write_text_file(path_str, content):
    out_path = Path(path_str)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")


def validate_root(root_path):
    """检查根目录；返回错误消息字符串，合法时返回 None。"""
    if not root_path.exists():
        return "目录不存在：%s" % root_path
    if not root_path.is_dir():
        return "路径不是目录：%s" % root_path
    if not os.access(root_path, os.R_OK):
        return "目录无读权限：%s" % root_path
    try:
        with os.scandir(root_path) as it:
            next(it, None)
    except OSError as exc:
        return "目录无读权限：%s（%s）" % (root_path, exc)
    return None


def build_parser():
    parser = argparse.ArgumentParser(
        prog="dir_tree",
        description="扫描目录生成可视化目录树与逐文件清单（只读、纯标准库）。",
    )
    parser.add_argument("dir", help="要扫描的目录")
    parser.add_argument("--depth", type=int, default=0, help="最大递归深度（0 不限，默认 0）")
    parser.add_argument("--ext", default=None, help="只保留指定扩展名，逗号分隔（大小写不敏感）")
    parser.add_argument("--dirs-only", action="store_true", help="只输出目录")
    parser.add_argument("--files-only", action="store_true", help="只输出文件")
    parser.add_argument("--show-size", action="store_true", help="树中文件后附大小")
    parser.add_argument("--show-mtime", action="store_true", help="树中文件后附修改日期")
    parser.add_argument("--sha256", action="store_true", help="计算文件 sha256（清单输出）")
    parser.add_argument("--sort", choices=("name", "size", "mtime"), default="name",
                        help="同层排序键（默认 name）")
    parser.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                        help="忽略规则，可重复；目录规则以 / 结尾")
    parser.add_argument("--ignore-file", default=None, metavar="FILE",
                        help="读取 .gitignore 风格忽略规则（支持 # 注释与 ! 取反）")
    parser.add_argument("--hidden", action="store_true", help="包含隐藏文件（. 开头）")
    parser.add_argument("--follow-symlinks", action="store_true", help="跟随符号链接并做环检测")
    parser.add_argument("--no-report", action="store_true", help="省略尾部汇总块")
    parser.add_argument("--top", type=int, default=5, help="汇总 Top-N 数量（默认 5）")
    parser.add_argument("-o", "--output", default=None, help="把主输出写入文件（UTF-8）")
    parser.add_argument("--format", dest="fmt", choices=("tree", "json", "csv"), default="tree",
                        help="主输出格式（默认 tree）")
    parser.add_argument("--csv", dest="csv_file", default=None, metavar="FILE",
                        help="额外导出逐文件 CSV")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.dirs_only and args.files_only:
        sys.stderr.write("错误：--dirs-only 与 --files-only 不能同时使用\n")
        return 1
    if args.depth < 0:
        sys.stderr.write("错误：--depth 必须是非负整数（0 表示不限）\n")
        return 1
    if args.top < 0:
        sys.stderr.write("错误：--top 必须是非负整数\n")
        return 1

    root_path = Path(args.dir)
    root_error = validate_root(root_path)
    if root_error:
        sys.stderr.write("错误：%s\n" % root_error)
        return 1

    file_rules = []
    if args.ignore_file:
        try:
            file_rules = load_ignore_file(args.ignore_file)
        except ValueError as exc:
            sys.stderr.write("错误：%s\n" % exc)
            return 1

    rules = [parse_rule(p) for p in DEFAULT_IGNORES]
    rules.extend(parse_rule(p) for p in args.ignore)
    rules.extend(file_rules)
    matcher = IgnoreMatcher(rules)

    root_nodes = scan_tree(root_path, args, matcher)
    all_entries = flatten_nodes(root_nodes, [])

    if args.dirs_only:
        entries = [e for e in all_entries if e.type == "dir"]
    elif args.files_only:
        entries = [e for e in all_entries if e.type == "file"]
    else:
        entries = list(all_entries)

    summary, files = summarize(entries, args.top)

    root_name = root_path.name
    if not root_name:
        try:
            root_name = root_path.resolve().name
        except OSError:
            root_name = str(root_path)
    if not root_name:
        root_name = str(root_path)

    if args.fmt == "json":
        primary = build_json(root_path, summary, entries)
    elif args.fmt == "csv":
        primary = build_csv(entries)
    else:
        lines = render_tree(root_name, root_nodes, entries, args)
        if not args.no_report:
            lines.append("")
            lines.extend(render_report(summary, files, args.top))
        primary = "\n".join(lines) + "\n"

    csv_text = build_csv(entries)

    try:
        if args.csv_file:
            write_text_file(args.csv_file, csv_text)
        if args.output:
            write_text_file(args.output, primary)
        else:
            sys.stdout.write(primary)
    except OSError as exc:
        sys.stderr.write("错误：写入输出文件失败：%s\n" % exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
