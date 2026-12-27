# -*- coding: utf-8 -*-
"""增量摄取清单：只对新增 / 变更的 Markdown 文件重新分块或触发回调。

用法：
  python scripts/ingest_manifest.py --dir "corpus"                  # 默认 --dry-run，只打印差异
  python scripts/ingest_manifest.py --dir "corpus" -r --apply       # 写入清单
  python scripts/ingest_manifest.py --dir "corpus" -r --apply --chunk --out "out"
  python scripts/ingest_manifest.py --dir "corpus" -r --apply \\
      --cmd "python chunk.py {file}"
  python scripts/ingest_manifest.py --dir "corpus" --json

清单默认存为当前目录下的 .ingest.json，记录每个 .md 的相对路径、sha256、mtime、大小。
纯标准库实现，保持仓库「独立脚本」形态，也可通过 `omni-md-toolkit ingest` 调用。
"""
import argparse
import hashlib
import json
import re
import shlex
import subprocess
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

DEFAULT_MANIFEST = ".ingest.json"
DEFAULT_MAX_CHARS = 1200
MANIFEST_VERSION = 1


# ---------------------------------------------------------------- 清单构建 / 比对

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_markdown(root, recursive=False):
    pattern = "**/*" if recursive else "*"
    files = [
        p for p in root.glob(pattern)
        if p.is_file() and p.suffix.lower() == ".md"
    ]
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def build_manifest(root, recursive=False):
    """扫描 root 下的 md 文件，返回 {相对路径: {sha256, mtime, size}}。"""
    result = {}
    for path in collect_markdown(root, recursive=recursive):
        rel = path.relative_to(root).as_posix()
        st = path.stat()
        result[rel] = {
            "sha256": sha256_file(path),
            "mtime": st.st_mtime,
            "size": st.st_size,
        }
    return dict(sorted(result.items()))


def load_manifest(path):
    """读取清单。返回 (files_dict, corrupt_flag)。

    清单不存在返回 ({}, False)；JSON 损坏或结构不对返回 ({}, True)。
    """
    p = Path(path)
    if not p.exists():
        return {}, False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}, True
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        return {}, True
    files = data["files"]
    for rel, meta in files.items():
        if (
            not isinstance(rel, str)
            or not isinstance(meta, dict)
            or not isinstance(meta.get("sha256"), str)
        ):
            return {}, True
    return files, False


def diff_manifests(old_files, new_files):
    """比对旧 / 新清单，返回 {added, changed, unchanged, removed} 四个有序列表。

    内容是否变化以 sha256 为准（仅 mtime 变动不算变更）。
    """
    added = [rel for rel in new_files if rel not in old_files]
    changed = [
        rel for rel in new_files
        if rel in old_files and old_files[rel].get("sha256") != new_files[rel]["sha256"]
    ]
    unchanged = [
        rel for rel in new_files
        if rel in old_files and old_files[rel].get("sha256") == new_files[rel]["sha256"]
    ]
    removed = [rel for rel in old_files if rel not in new_files]
    return {
        "added": sorted(added),
        "changed": sorted(changed),
        "unchanged": sorted(unchanged),
        "removed": sorted(removed),
    }


def write_manifest(path, files):
    p = Path(path)
    if p.parent and str(p.parent) not in ("", "."):
        p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": MANIFEST_VERSION, "files": files}
    p.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


# ---------------------------------------------------------------- 分块内核（与 examples/rag_ingest.py 口径一致）

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")


def _is_table_line(line):
    stripped = line.strip()
    return stripped.startswith("|") or ("|" in stripped and bool(_TABLE_SEP_RE.match(stripped)))


def _parse_sections(md_text):
    lines = md_text.splitlines()
    n = len(lines)
    i = 0
    stack = []
    sections = []
    current_path = []
    current_blocks = []

    def flush_section():
        if current_blocks:
            sections.append((list(current_path), list(current_blocks)))
            current_blocks.clear()

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        fm = _FENCE_OPEN_RE.match(line)
        if fm:
            marker = fm.group(1)
            fence_char = marker[0]
            fence_len = len(marker)
            close_re = re.compile(rf"^\s{{0,3}}{re.escape(fence_char)}{{{fence_len},}}\s*$")
            buf = [line]
            i += 1
            while i < n:
                buf.append(lines[i])
                if close_re.match(lines[i]):
                    i += 1
                    break
                i += 1
            current_blocks.append("\n".join(buf))
            continue

        hm = _HEADING_RE.match(line)
        if hm:
            flush_section()
            level = len(hm.group(1))
            title = hm.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            current_path = [h for _, h in stack]
            current_blocks.append(line.strip())
            i += 1
            continue

        if _is_table_line(line) and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            buf = [line, lines[i + 1]]
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                buf.append(lines[i])
                i += 1
            current_blocks.append("\n".join(buf))
            continue

        buf = [line]
        i += 1
        while i < n and lines[i].strip():
            nxt = lines[i]
            if _FENCE_OPEN_RE.match(nxt) or _HEADING_RE.match(nxt):
                break
            if _is_table_line(nxt) and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
                break
            buf.append(nxt)
            i += 1
        current_blocks.append("\n".join(buf))

    flush_section()
    return sections


def chunk_markdown(md_text, source, max_chars=DEFAULT_MAX_CHARS):
    if max_chars <= 0:
        raise ValueError("max_chars must be a positive integer")
    if not md_text or not md_text.strip():
        return []

    sections = _parse_sections(md_text)
    chunks = []
    for heading_path, blocks in sections:
        if len(blocks) == 1 and heading_path and _HEADING_RE.match(blocks[0]):
            continue
        buf = []
        buf_len = 0
        for block in blocks:
            sep_len = 2 if buf else 0
            if buf and buf_len + sep_len + len(block) > max_chars:
                if len(buf) == 1 and heading_path and _HEADING_RE.match(buf[0]):
                    buf = [block]
                    buf_len = len(block)
                    continue
                text = "\n\n".join(buf)
                chunks.append({
                    "text": text,
                    "heading_path": heading_path,
                    "source": source,
                    "chunk_index": len(chunks),
                    "char_count": len(text),
                })
                buf = [block]
                buf_len = len(block)
            else:
                buf.append(block)
                buf_len += sep_len + len(block)
        if buf:
            text = "\n\n".join(buf)
            chunks.append({
                "text": text,
                "heading_path": heading_path,
                "source": source,
                "chunk_index": len(chunks),
                "char_count": len(text),
            })
    return chunks


# ---------------------------------------------------------------- 变更后的动作

def run_cmd_callback(cmd_template, file_path):
    """执行 --cmd 回调，替换 {file} 占位符。返回 (ok, err)。"""
    if "{file}" not in cmd_template:
        return False, "--cmd 缺少 {file} 占位符"
    parts = [p.replace("{file}", str(file_path)) for p in shlex.split(cmd_template)]
    proc = subprocess.run(
        parts,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode == 0:
        return True, ""
    detail = (proc.stderr or proc.stdout).strip().splitlines()
    reason = detail[-1] if detail else f"exit code {proc.returncode}"
    return False, f"rc={proc.returncode}: {reason}"


def chunk_file(root, rel, out_dir, max_chars=DEFAULT_MAX_CHARS):
    """把一个 md 分块输出为 out/<相对路径去后缀>.chunks.jsonl。返回块数。"""
    src = root / rel
    md_text = src.read_text(encoding="utf-8", errors="replace")
    chunks = chunk_markdown(md_text, source=rel, max_chars=max_chars)
    out_path = (Path(out_dir) / rel).with_suffix(".chunks.jsonl")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as fh:
        for ch in chunks:
            fh.write(json.dumps(ch, ensure_ascii=False) + "\n")
    return len(chunks)


# ---------------------------------------------------------------- 命令行

def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="增量摄取清单：只对新增 / 变更的 Markdown 文件重新分块或触发回调。",
    )
    ap.add_argument("--dir", required=True, help="要扫描的 Markdown 语料目录")
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST,
                    help=f"清单文件路径（默认 {DEFAULT_MANIFEST}）")
    ap.add_argument("-r", "--recursive", action="store_true", help="递归扫描子目录")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只输出差异，不写盘（默认）")
    mode.add_argument("--apply", action="store_true", help="写入新清单并执行可选回调 / 分块")
    ap.add_argument("--cmd", default=None, help="对新增 / 变更文件执行回调命令，{file} 为文件占位符")
    ap.add_argument("--chunk", action="store_true", help="对新增 / 变更文件本地分块并输出到 --out")
    ap.add_argument("--out", default=None, help="--chunk 的输出目录（保留相对路径结构）")
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS,
                    help=f"--chunk 的每块目标字符数（默认 {DEFAULT_MAX_CHARS}）")
    ap.add_argument("--json", action="store_true", help="以 JSON 结构化输出差异")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    root = Path(args.dir)
    if not root.exists() or not root.is_dir():
        print(f"错误：目录不存在：{root}", file=sys.stderr)
        return 2
    if args.max_chars <= 0:
        print("错误：--max-chars 必须是正整数。", file=sys.stderr)
        return 2
    if args.chunk and not args.out:
        print("错误：--chunk 需要同时指定 --out 目录。", file=sys.stderr)
        return 2

    old_files, corrupt = load_manifest(args.manifest)
    if corrupt:
        print(f"警告：清单 {args.manifest} 损坏或格式不合法，将重建。", file=sys.stderr)

    new_files = build_manifest(root, recursive=args.recursive)
    diff = diff_manifests(old_files, new_files)
    apply_mode = bool(args.apply)
    targets = diff["added"] + diff["changed"]

    failures = []
    chunk_counts = {}
    if apply_mode:
        if args.cmd:
            for rel in targets:
                ok, err = run_cmd_callback(args.cmd, root / rel)
                if not ok:
                    failures.append((rel, err))
        if args.chunk:
            for rel in targets:
                try:
                    chunk_counts[rel] = chunk_file(root, rel, args.out, max_chars=args.max_chars)
                except OSError as exc:
                    failures.append((rel, str(exc)))
        write_manifest(args.manifest, new_files)

    summary = {
        "added": len(diff["added"]),
        "changed": len(diff["changed"]),
        "unchanged": len(diff["unchanged"]),
        "removed": len(diff["removed"]),
    }

    if args.json:
        payload = {
            "mode": "apply" if apply_mode else "dry-run",
            "manifest": str(args.manifest),
            "summary": summary,
            "added": diff["added"],
            "changed": diff["changed"],
            "unchanged": diff["unchanged"],
            "removed": diff["removed"],
            "failures": [{"file": rel, "error": err} for rel, err in failures],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            f"新增 {summary['added']} / 变更 {summary['changed']} / "
            f"未变 {summary['unchanged']} / 删除 {summary['removed']}"
        )
        for label, key in (("新增", "added"), ("变更", "changed"), ("删除", "removed")):
            for rel in diff[key]:
                print(f"  [{label}] {rel}")
        if apply_mode:
            print(f"清单已写入：{args.manifest}")
            if args.chunk:
                for rel, count in sorted(chunk_counts.items()):
                    print(f"  [分块] {rel} -> {count} 块")
        else:
            print("（dry-run：未写入清单）")
        for rel, err in failures:
            print(f"  [失败] {rel}: {err}", file=sys.stderr)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
