# -*- coding: utf-8 -*-
"""批量转换清单与断点续跑（batch_md）。

在 pipeline 的目录批量转换之上，只增加：
  - 清单 OUT/manifest.jsonl（每个源文件一行，记录 sha256 与状态，同 source 保留最新）
  - 断点续跑（同 source 且 sha256 未变、上次成功/跳过 → 跳过）
  - 失败隔离（单个文件失败不影响其他文件，stderr 打一行原因）
  - 并发（--jobs N，ThreadPoolExecutor；每个任务独立子进程）
  - 汇总（--json 输出 {processed, skipped, failed, total}）

转换本身不重写：每个文件复用 pipeline.process_file() 的流程（子进程调用 convert.py，
参数与 pipeline 一致：源文件 -o <out>.md --no-clean --no-gate；随后自整理 + 门禁）。

用法：
  python scripts/batch_md.py <DIR> --out OUT
  python scripts/batch_md.py <DIR> --out OUT --ext .txt,.docx --jobs 2
  python scripts/batch_md.py <DIR> --out OUT --force
  python scripts/batch_md.py <DIR> --out OUT --retry-failed
  python scripts/batch_md.py <DIR> --out OUT --dry-run
"""

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TOOLKIT_DIR = Path(__file__).parent.resolve()
DEFAULT_EXTS = (".md", ".txt", ".docx", ".pptx", ".pdf")
MANIFEST_NAME = "manifest.jsonl"


def _load_pipeline():
    spec = importlib.util.spec_from_file_location(
        "omdt_batch_pipeline", TOOLKIT_DIR / "pipeline.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_PIPELINE = _load_pipeline()


def parse_exts(values):
    if not values:
        return set(DEFAULT_EXTS)
    exts = set()
    for value in values:
        for part in value.split(","):
            part = part.strip().lower()
            if not part:
                continue
            if not part.startswith("."):
                part = "." + part
            exts.add(part)
    return exts or set(DEFAULT_EXTS)


def collect_sources(target_dir, exts, exclude_dir=None):
    exclude = None
    if exclude_dir is not None:
        exclude = exclude_dir.resolve()
    files = []
    for p in target_dir.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in exts:
            continue
        if exclude is not None and (p.resolve() == exclude or exclude in p.resolve().parents):
            continue
        files.append(p.resolve())
    return sorted(files)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(manifest_path):
    records = {}
    if not manifest_path.is_file():
        return records
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict) and obj.get("source"):
                    records[obj["source"]] = obj
    except OSError:
        pass
    return records


def save_manifest(manifest_path, records):
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_name(manifest_path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for rec in records.values():
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(str(tmp), str(manifest_path))


def now_ts():
    return datetime.now().isoformat(timespec="seconds")


def _one_line(text):
    return " ".join(str(text).split())


def convert_one(source_str, out_dir_str):
    source = Path(source_str)
    out_dir = Path(out_dir_str)
    md_path = out_dir / (source.stem + ".md")
    try:
        args = argparse.Namespace(
            out=str(out_dir),
            skip_exists=False,
            reorganize_only=False,
            lint_only=False,
            proj_md=False,
            no_lint=False,
            pdf_engine="extract_text",
            keep_decor=False,
        )
        res = _PIPELINE.process_file(source, args)
        failed = _PIPELINE._outcome_failed(res)
        md_path = Path(res.get("md_path") or md_path)
        error = ""
        if failed:
            reasons = []
            for rep in res.get("reports", []):
                if rep.startswith(("[失败]", "[FAIL]", "[UNKNOWN]")):
                    reasons.append(rep)
            if not reasons:
                for line in res.get("logs", []):
                    s = line.strip()
                    if s and ("失败" in s or "异常" in s):
                        reasons.append(s)
            error = _one_line(" | ".join(reasons) if reasons else "转换失败")
        size = md_path.stat().st_size if md_path.is_file() else 0
        return {
            "status": "failed" if failed else "ok",
            "out": str(md_path),
            "error": error,
            "bytes": size,
        }
    except Exception as e:
        return {
            "status": "failed",
            "out": str(md_path),
            "error": _one_line("处理异常: %s: %s" % (type(e).__name__, e)),
            "bytes": 0,
        }


def _positive_int(value):
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("必须是正整数：%s" % value)
    if n < 1:
        raise argparse.ArgumentTypeError("必须 >= 1：%s" % value)
    return n


def _is_completed(rec, sha):
    return bool(rec
                and rec.get("status") in ("ok", "skipped")
                and rec.get("sha256") == sha)


def plan_source(rec, sha, force, retry_failed):
    """返回 True 表示本次需要转换；False 表示跳过。"""
    if retry_failed:
        return bool(rec and rec.get("status") == "failed")
    if force:
        return True
    if _is_completed(rec, sha):
        return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="omni-md-toolkit 批量转换清单与断点续跑")
    parser.add_argument("folder", help="待处理的文件夹路径")
    parser.add_argument("--out", required=True, help="输出目录（清单写入 OUT/manifest.jsonl）")
    parser.add_argument("--ext", action="append", default=None,
                        help="只处理指定扩展名（逗号分隔或重复传入，如 .txt,.docx）")
    parser.add_argument("--jobs", type=_positive_int, default=1,
                        help="并发转换文件数（默认 1）")
    parser.add_argument("--force", action="store_true", help="忽略清单，强制重跑全部文件")
    parser.add_argument("--retry-failed", action="store_true", help="只重跑清单中上次失败的文件")
    parser.add_argument("--fail-fast", action="store_true", help="遇到首个失败后停止处理剩余文件")
    parser.add_argument("--dry-run", action="store_true", help="只打印将处理哪些文件，不写盘")
    parser.add_argument("--json", dest="json_output", action="store_true",
                        help="stdout 只输出一行 JSON：{processed, skipped, failed, total}")
    args = parser.parse_args(argv)

    target_dir = Path(args.folder).resolve()
    out_dir = Path(args.out).resolve()
    exts = parse_exts(args.ext)

    def emit(msg):
        if args.json_output:
            sys.stderr.write(msg + "\n")
            sys.stderr.flush()
        else:
            sys.stdout.write(msg + "\n")
            sys.stdout.flush()

    def fail_msg(msg):
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()

    if not target_dir.exists() or not target_dir.is_dir():
        fail_msg("[错误] 目录不存在: %s" % args.folder)
        if args.json_output:
            sys.stdout.write(json.dumps(
                {"processed": 0, "skipped": 0, "failed": 0, "total": 0},
                ensure_ascii=False) + "\n")
            sys.stdout.flush()
        return 1

    files = collect_sources(target_dir, exts, exclude_dir=out_dir)
    manifest_path = out_dir / MANIFEST_NAME
    records = load_manifest(manifest_path)

    planned = []
    skipped = 0
    processed = 0
    failed = 0
    for source in files:
        key = str(source)
        rec = records.get(key)
        try:
            sha = file_sha256(source)
        except OSError as e:
            if args.dry_run:
                planned.append((source, "", None))
                continue
            error = _one_line("读取源文件失败: %s" % e)
            md_path = out_dir / (source.stem + ".md")
            records[key] = {
                "source": key,
                "out": str(md_path),
                "sha256": "",
                "status": "failed",
                "error": error,
                "ts": now_ts(),
                "bytes": 0,
            }
            save_manifest(manifest_path, records)
            failed += 1
            fail_msg("[失败] %s: %s" % (source, error))
            continue
        if plan_source(rec, sha, args.force, args.retry_failed):
            planned.append((source, sha, rec))
        else:
            skipped += 1
            if args.dry_run:
                continue
            md_path = Path(rec.get("out") or (out_dir / (source.stem + ".md")))
            size = md_path.stat().st_size if md_path.is_file() else int(rec.get("bytes") or 0)
            records[key] = {
                "source": key,
                "out": str(md_path),
                "sha256": sha,
                "status": "skipped",
                "error": "",
                "ts": now_ts(),
                "bytes": size,
            }
            save_manifest(manifest_path, records)
            emit("[跳过] %s" % source)

    if args.dry_run:
        for source, _sha, _rec in planned:
            emit("[dry-run] 将处理: %s -> %s" % (source, out_dir / (source.stem + ".md")))
        if args.json_output:
            sys.stdout.write(json.dumps(
                {"processed": 0, "skipped": skipped, "failed": 0, "total": len(files)},
                ensure_ascii=False) + "\n")
            sys.stdout.flush()
        return 0

    def handle(source, sha, result):
        nonlocal processed, failed
        key = str(source)
        rec = {
            "source": key,
            "out": result["out"],
            "sha256": sha,
            "status": result["status"],
            "error": result["error"],
            "ts": now_ts(),
            "bytes": result["bytes"],
        }
        records[key] = rec
        save_manifest(manifest_path, records)
        if result["status"] == "ok":
            processed += 1
            emit("[ok] %s -> %s" % (source, result["out"]))
        else:
            failed += 1
            fail_msg("[失败] %s: %s" % (source, result["error"] or "转换失败"))

    stopped = False
    if args.jobs > 1 and planned:
        with ThreadPoolExecutor(max_workers=args.jobs) as ex:
            futures = [ex.submit(convert_one, str(s), str(out_dir)) for s, _sha, _rec in planned]
            for (source, sha, _rec), fut in zip(planned, futures):
                if stopped:
                    fut.cancel()
                    continue
                result = fut.result()
                handle(source, sha, result)
                if args.fail_fast and result["status"] == "failed":
                    stopped = True
    else:
        for source, sha, _rec in planned:
            if stopped:
                break
            result = convert_one(str(source), str(out_dir))
            handle(source, sha, result)
            if args.fail_fast and result["status"] == "failed":
                stopped = True

    total = len(files)
    emit("[汇总] total=%d processed=%d skipped=%d failed=%d"
         % (total, processed, skipped, failed))
    if args.json_output:
        sys.stdout.write(json.dumps(
            {"processed": processed, "skipped": skipped, "failed": failed, "total": total},
            ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
