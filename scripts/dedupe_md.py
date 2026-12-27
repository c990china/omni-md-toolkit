# -*- coding: utf-8 -*-
"""Markdown 语料近重复检测（去重）：只读扫描，默认 dry-run，不删除任何文件。

把内容高度相似的 .md 文件（同文档多副本、改了几段的旧版等）按相似度聚成组，
输出重复分组，供 RAG 语料缩减 embedding 与检索噪音。

用法：
  python scripts/dedupe_md.py "目录"                       # 非递归扫描
  python scripts/dedupe_md.py "目录" -r                     # 递归扫描
  python scripts/dedupe_md.py a.md b.md c.md                # 指定若干 .md
  python scripts/dedupe_md.py "目录" -r --json groups.json  # 机器可读分组
  python scripts/dedupe_md.py "目录" -r --algo minhash      # 改用 MinHash
  python scripts/dedupe_md.py "目录" -r --delete --confirm  # 删除组内非代表文件

常用开关：
  --threshold FLOAT   相似度阈值（默认 0.92，>= 阈值归为一组）
  --algo NAME         simhash（默认）或 minhash
  --keep-code         保留代码块内容参与指纹（默认剥离）
  --json FILE         输出重复分组 JSON（每组含代表 + 重复文件 + 相似度）
  --dry-run           只报告不删除（默认）
  --delete            删除组内非代表文件（危险：必须同时给 --confirm）

退出码：
  0 成功    1 输入路径无效    2 参数/确认不满足（如 --delete 缺 --confirm）
"""
import argparse
import importlib.util
import json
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

try:
    from omni_md_toolkit import dedupe
except ImportError:
    # 未安装 / 源码直跑：按文件路径加载内核，避免命中环境里其他版本的同名包
    _DEDUPE_PATH = (Path(__file__).resolve().parent.parent
                    / "src" / "omni_md_toolkit" / "dedupe.py")
    _spec = importlib.util.spec_from_file_location(
        "omni_md_toolkit_dedupe_standalone", _DEDUPE_PATH)
    dedupe = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(dedupe)


# ---------------------------------------------------------------- 文件收集 / 读取

def collect_md_files(inputs, recursive=False):
    """收集 .md 文件（绝对路径去重并排序）；返回 (files, missing_inputs)。"""
    files = []
    seen = set()
    missing = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            for child in sorted(it):
                if child.is_file() and child.suffix.lower() == ".md":
                    key = str(child.resolve())
                    if key not in seen:
                        seen.add(key)
                        files.append(child)
        elif p.is_file():
            key = str(p.resolve())
            if key not in seen:
                seen.add(key)
                files.append(p)
        else:
            missing.append(raw)
    files.sort(key=lambda x: str(x))
    return files, missing


def read_markdown(path):
    """读取文本文件；二进制 / 非 UTF-8 内容返回 None（干净跳过，不报错）。"""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


# ---------------------------------------------------------------- 分组报告

def build_report(files, threshold, algo, keep_code, shingle=4, window=64):
    """计算指纹并聚类，返回 (report_dict, skipped_paths)。"""
    docs = []
    skipped = []
    for path in files:
        text = read_markdown(path)
        if text is None:
            skipped.append(str(path))
            continue
        normalized = dedupe.normalize_text(text, keep_code=keep_code)
        fp = dedupe.fingerprint(normalized, algo=algo, shingle=shingle, window=window)
        docs.append((str(path), fp))

    fps = [fp for _, fp in docs]
    groups_raw = dedupe.cluster_fingerprints(fps, threshold=threshold)

    groups = []
    for g in groups_raw:
        rep_path = docs[g["rep"]][0]
        dup_paths = []
        sims = {}
        for m in g["members"]:
            dup_path = docs[m["index"]][0]
            dup_paths.append(dup_path)
            sims[dup_path] = round(float(m["similarity"]), 6)
        groups.append({
            "representative": rep_path,
            "duplicates": dup_paths,
            "similarities": sims,
            "min_similarity": min(sims.values()) if sims else None,
        })

    report = {
        "algo": algo,
        "threshold": threshold,
        "total_files": len(docs),
        "skipped_files": skipped,
        "duplicate_groups": len(groups),
        "groups": groups,
    }
    return report, skipped


def print_report(report):
    print(f"算法 {report['algo']}，阈值 {report['threshold']}，"
          f"共扫描 {report['total_files']} 个文件，发现 {report['duplicate_groups']} 组重复。")
    if report["skipped_files"]:
        print(f"跳过 {len(report['skipped_files'])} 个二进制/不可读文件。")
    for i, group in enumerate(report["groups"], 1):
        print(f"\n[{i}] 代表：{group['representative']}")
        sims = group["similarities"]
        for dup in group["duplicates"]:
            print(f"    重复：{dup}（相似度 {sims[dup]:.4f}）")


# ---------------------------------------------------------------- 入口

def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Markdown 语料近重复检测（只读；默认干跑，不删除文件）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='示例：\n'
               '  python scripts/dedupe_md.py "docs" -r\n'
               '  python scripts/dedupe_md.py a.md b.md --json groups.json\n'
               '  python scripts/dedupe_md.py "docs" -r --delete --confirm',
    )
    parser.add_argument("paths", nargs="+", help="输入的目录或 .md 文件（可多个）")
    parser.add_argument("-r", "--recursive", action="store_true", help="递归扫描子目录")
    parser.add_argument("--threshold", type=float, default=0.92,
                        help="相似度阈值（默认 0.92，>= 阈值归为一组）")
    parser.add_argument("--algo", choices=["simhash", "minhash"], default="simhash",
                        help="指纹算法（默认 simhash）")
    parser.add_argument("--keep-code", action="store_true",
                        help="保留代码块内容参与指纹（默认剥离代码块与 HTML 噪声）")
    parser.add_argument("--json", dest="json_out", metavar="FILE",
                        help="把重复分组写入 JSON 文件")
    parser.add_argument("--dry-run", action="store_true",
                        help="只报告不删除（默认行为）")
    parser.add_argument("--delete", action="store_true",
                        help="删除组内非代表文件（危险，需同时提供 --confirm）")
    parser.add_argument("--confirm", action="store_true",
                        help="确认执行 --delete 的删除操作")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if not (0.0 <= args.threshold <= 1.0):
        print("错误：--threshold 必须在 0 到 1 之间。", file=sys.stderr)
        return 2

    files, missing = collect_md_files(args.paths, recursive=args.recursive)
    if missing:
        for m in missing:
            print(f"错误：路径不存在：{m}", file=sys.stderr)
        return 1
    if not files:
        print("未找到任何 .md 文件。")
        if args.json_out:
            report = {
                "algo": args.algo, "threshold": args.threshold, "total_files": 0,
                "skipped_files": [], "duplicate_groups": 0, "groups": [],
            }
            Path(args.json_out).write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    will_delete = args.delete and not args.dry_run
    if will_delete and not args.confirm:
        print("拒绝删除：--delete 需要同时提供 --confirm。本次未删除任何文件。",
              file=sys.stderr)
        return 2

    report, skipped = build_report(
        files, args.threshold, args.algo, args.keep_code)

    print_report(report)

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nJSON 已写入：{out_path}")

    if will_delete and report["groups"]:
        removed = 0
        for group in report["groups"]:
            for dup in group["duplicates"]:
                try:
                    Path(dup).unlink()
                    removed += 1
                except OSError as exc:
                    print(f"删除失败：{dup}（{exc}）", file=sys.stderr)
        print(f"已删除 {removed} 个重复文件（保留每组代表）。")
    elif args.delete and args.dry_run:
        print("\n干跑模式：未删除任何文件。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
