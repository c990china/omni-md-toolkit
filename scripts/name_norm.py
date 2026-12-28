# -*- coding: utf-8 -*-
"""批量文件名规范化与碰撞检测（默认只出计划，不落盘）。

对目录里的 Markdown 及配套资源文件做文件名规范化：全角转半角、剔除
Windows 非法字符与控制字符、折叠连续空白与 ``-`` / ``_``、可选 ASCII
小写、超长主干截断。只改文件名，不改文件内容，也不改文档内部链接；
``--map`` 产出的 old → new 映射供后续链接修复流程使用。

用法：
  python scripts/name_norm.py "docs"                     # 只出计划（dry-run）
  python scripts/name_norm.py "docs" --recursive --json
  python scripts/name_norm.py "docs" --apply --map map.json
"""
import argparse
import fnmatch
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


DEFAULT_EXTS = ("md", "markdown", "txt", "png", "jpg", "jpeg", "gif", "svg", "webp", "pdf")
ILLEGAL_CHARS = set('<>:"/\\|?*')
SEP_RE = re.compile(r"[\s\-_]+")


def to_halfwidth(text):
    """全角字母 / 数字 / 空格 / 标点 → 半角，全角空格 U+3000 → 普通空格。"""
    chars = []
    for ch in text:
        code = ord(ch)
        if code == 0x3000:
            chars.append(" ")
        elif 0xFF01 <= code <= 0xFF5E:
            chars.append(chr(code - 0xFEE0))
        else:
            chars.append(ch)
    return "".join(chars)


def split_name(name):
    """拆成 (主干, 扩展名)。双扩展名 ``a.tar.gz`` 的主干是 ``a.tar``，扩展名是 ``.gz``；
    无扩展名（含 ``.gitignore`` 这类点开头名）返回空扩展名。"""
    idx = name.rfind(".")
    if idx > 0:
        return name[:idx], name[idx:]
    return name, ""


def normalize_stem(stem, connector="-", ascii_lower=False, max_stem=80):
    """规范化主干，返回 (新主干, 是否回退 unnamed)。扩展名由调用方原样保留。"""
    stem = to_halfwidth(stem)
    kept = []
    for ch in stem:
        if ch in ILLEGAL_CHARS:
            continue
        if unicodedata.category(ch) == "Cc":
            continue
        kept.append(ch)
    stem = "".join(kept)
    stem = SEP_RE.sub(connector, stem)
    if connector == " ":
        stem = stem.strip()
    else:
        stem = stem.strip().strip(connector).strip()
    if ascii_lower:
        stem = "".join(ch.lower() if "A" <= ch <= "Z" else ch for ch in stem)
    if len(stem) > max_stem:
        stem = stem[:max_stem]
        if connector == " ":
            stem = stem.rstrip()
        else:
            stem = stem.rstrip(connector).rstrip()
    if not stem:
        return "unnamed", True
    return stem, False


def normalize_name_ex(name, connector="-", ascii_lower=False, max_stem=80):
    stem, ext = split_name(name)
    new_stem, warned = normalize_stem(stem, connector=connector, ascii_lower=ascii_lower, max_stem=max_stem)
    return new_stem + ext, warned


def normalize_name(name, connector="-", ascii_lower=False, max_stem=80):
    return normalize_name_ex(name, connector=connector, ascii_lower=ascii_lower, max_stem=max_stem)[0]


def parse_exts(raw):
    exts = set()
    for part in raw.split(","):
        item = part.strip().lower()
        if not item:
            continue
        if not item.startswith("."):
            item = "." + item
        exts.add(item)
    return exts


def ignore_match(rel_posix, name, patterns):
    for pat in patterns:
        if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_posix, pat):
            return True
    return False


def collect_files(root, exts, recursive, ignore_patterns):
    """返回 [(path, rel_dir_posix)]：跳过符号链接、.git 与 _ 开头目录。"""
    found = []

    def keep_dir(dirpath, names):
        kept = []
        for name in sorted(names):
            if name == ".git" or name.startswith("_"):
                continue
            sub = Path(dirpath) / name
            if sub.is_symlink():
                continue
            rel = sub.relative_to(root).as_posix()
            if ignore_match(rel, name, ignore_patterns):
                continue
            kept.append(name)
        return kept

    if recursive:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = keep_dir(dirpath, dirnames)
            for name in sorted(filenames):
                path = Path(dirpath) / name
                if path.is_symlink() or not path.is_file():
                    continue
                rel = path.relative_to(root)
                if ignore_match(rel.as_posix(), name, ignore_patterns):
                    continue
                if path.suffix.lower() in exts:
                    found.append((path, rel.parent.as_posix() if rel.parent.as_posix() != "." else ""))
    else:
        for path in sorted(root.iterdir(), key=lambda p: p.name):
            if path.is_symlink() or not path.is_file():
                continue
            if ignore_match(path.name, path.name, ignore_patterns):
                continue
            if path.suffix.lower() in exts:
                found.append((path, ""))
    found.sort(key=lambda item: item[0].relative_to(root).as_posix())
    return found


def build_plan(root, exts, recursive, ignore_patterns, connector="-", ascii_lower=False, max_stem=80):
    files = collect_files(root, exts, recursive, ignore_patterns)
    entries = []
    warned = 0
    for path, rel_dir in files:
        new_name, fallback = normalize_name_ex(
            path.name, connector=connector, ascii_lower=ascii_lower, max_stem=max_stem)
        if fallback:
            warned += 1
        rel_rel = path.relative_to(root).as_posix()
        entries.append({
            "path": path,
            "old": path.name,
            "new": new_name,
            "rel_dir": rel_dir,
            "rel": rel_rel,
            "status": "keep" if new_name == path.name else "rename",
        })

    rename_candidates = [e for e in entries if e["status"] == "rename"]
    groups = {}
    for e in rename_candidates:
        key = (e["rel_dir"], e["new"].casefold())
        groups.setdefault(key, []).append(e)
    collision_groups = []
    for key, members in groups.items():
        if len(members) > 1:
            collision_groups.append(members)
            for e in members:
                e["status"] = "collision"

    rename_sources = {(e["rel_dir"], e["old"]) for e in rename_candidates if e["status"] == "rename"}
    for e in rename_candidates:
        if e["status"] != "rename":
            continue
        old_cf = e["old"].casefold()
        new_cf = e["new"].casefold()
        if old_cf == new_cf:
            continue
        target = e["path"].parent / e["new"]
        if (e["rel_dir"], e["new"]) in rename_sources:
            continue
        if target.exists():
            e["status"] = "exists"
        elif e["old"] != e["new"] and target.name.casefold() in {
            p.name.casefold() for p in e["path"].parent.iterdir() if p.name != e["old"]
        }:
            e["status"] = "exists"

    plan = []
    for e in entries:
        plan.append({
            "old": e["old"],
            "new": e["new"],
            "status": e["status"],
            "rel_dir": e["rel_dir"],
        })
    summary = {"rename": 0, "keep": 0, "collision": 0, "exists": 0}
    for item in plan:
        summary[item["status"]] += 1
    meta = {
        "scanned": len(entries),
        "plan": plan,
        "summary": summary,
        "warned": warned,
        "collision_groups": collision_groups,
        "entries": entries,
    }
    return meta


def apply_plan(root, entries):
    """全量原子应用：先全部改临时名，再改目标名；任一失败回滚已改项。"""
    items = [e for e in entries if e["status"] == "rename"]
    if not items:
        return
    staged = []
    try:
        for idx, e in enumerate(items):
            old_path = e["path"]
            tmp = old_path.parent / (".name_norm_tmp_%d_%d" % (os.getpid(), idx))
            while tmp.exists():
                tmp = tmp.parent / (tmp.name + "_x")
            old_path.rename(tmp)
            staged.append({"entry": e, "old": old_path, "tmp": tmp, "target": old_path.parent / e["new"],
                           "state": "staged"})
        for rec in staged:
            rec["tmp"].rename(rec["target"])
            rec["state"] = "finalized"
    except OSError:
        for rec in reversed(staged):
            try:
                if rec["state"] == "finalized":
                    rec["target"].rename(rec["tmp"])
                    rec["state"] = "staged"
                rec["tmp"].rename(rec["old"])
            except OSError:
                pass
        raise


def write_map(root, entries, map_file):
    mapping = {}
    for e in entries:
        if e["status"] != "rename":
            continue
        new_rel = (Path(e["rel_dir"]) / e["new"]).as_posix() if e["rel_dir"] else e["new"]
        mapping[e["rel"]] = new_rel
    out_path = Path(map_file)
    if out_path.parent and not out_path.parent.exists():
        out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(mapping, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8")


def print_plan(root, meta):
    print("扫描目录：%s" % root)
    for item in meta["plan"]:
        where = ("%s/%s" % (item["rel_dir"], item["old"])) if item["rel_dir"] else item["old"]
        new_where = ("%s/%s" % (item["rel_dir"], item["new"])) if item["rel_dir"] else item["new"]
        print("%-9s %s -> %s" % (item["status"], where, new_where))
    for members in meta["collision_groups"]:
        paths = " 与 ".join(
            ("%s/%s" % (e["rel_dir"], e["old"])) if e["rel_dir"] else e["old"] for e in members)
        print("碰撞：%s 均规范化为 %s（原因：同一目录规范化后目标名相同，未执行任何重命名）"
              % (paths, members[0]["new"]))
    if meta["warned"]:
        print("警告：%d 个文件名规范化后为空，已回退为 unnamed" % meta["warned"])
    s = meta["summary"]
    print("汇总：扫描 %d，rename %d，keep %d，collision %d，exists %d"
          % (meta["scanned"], s["rename"], s["keep"], s["collision"], s["exists"]))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="name_norm",
        description="批量文件名规范化与碰撞检测（默认 dry-run，只出计划不落盘）。",
    )
    parser.add_argument("directory", help="要处理的目录")
    parser.add_argument("--ext", default=",".join("." + e for e in DEFAULT_EXTS),
                        help="限定扩展名，逗号分隔（大小写不敏感；默认 .md,.markdown 及常见配套资源）")
    parser.add_argument("--recursive", action="store_true", help="递归处理子目录")
    parser.add_argument("--apply", action="store_true", help="真正执行重命名（默认只预览）")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    parser.add_argument("--map", dest="map_file", help="把 old→new 相对路径映射写成 JSON 文件")
    parser.add_argument("--space", default="-", help="连接符：- / _ / 空格（默认 -）")
    parser.add_argument("--ascii-lower", action="store_true", help="仅把 ASCII 大写字母转小写")
    parser.add_argument("--max-stem", type=int, default=80, help="主干最大字符数（默认 80，下限 1）")
    parser.add_argument("--ignore", action="append", default=[], help="排除的 glob（可多次指定）")
    args = parser.parse_args(argv)

    root = Path(args.directory)
    if not root.exists():
        print("错误：目录不存在：%s" % args.directory, file=sys.stderr)
        return 1
    if not root.is_dir():
        print("错误：路径不是目录：%s" % args.directory, file=sys.stderr)
        return 1
    if args.space not in ("-", "_", " "):
        print("错误：--space 只接受 -、_ 或空格", file=sys.stderr)
        return 1
    if args.max_stem < 1:
        print("错误：--max-stem 必须 >= 1", file=sys.stderr)
        return 1
    exts = parse_exts(args.ext)
    if not exts:
        print("错误：--ext 未提供有效扩展名", file=sys.stderr)
        return 1

    meta = build_plan(
        root, exts, args.recursive, args.ignore,
        connector=args.space, ascii_lower=args.ascii_lower, max_stem=args.max_stem)

    if args.json:
        print(json.dumps(
            {"scanned": meta["scanned"], "plan": meta["plan"], "summary": meta["summary"]},
            ensure_ascii=False, indent=2))
    else:
        print_plan(root, meta)

    if args.map_file:
        try:
            write_map(root, meta["entries"], args.map_file)
        except OSError as exc:
            print("错误：写入映射文件失败：%s（%s）" % (args.map_file, exc), file=sys.stderr)
            return 1

    if meta["summary"]["collision"]:
        return 1
    if args.apply:
        try:
            apply_plan(root, meta["entries"])
        except OSError as exc:
            print("错误：重命名失败，已回滚：%s" % exc, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
