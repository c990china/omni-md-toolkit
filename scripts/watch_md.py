# -*- coding: utf-8 -*-
"""目录监听增量转换：盯住源目录，文件新增/变更/删除时自动重跑转换。

用法：
  python watch_md.py --in docs_src --out docs_md
  python watch_md.py --in docs_src --out docs_md --interval 3
  python watch_md.py --in docs_src --out docs_md --once --json
  python watch_md.py --in docs_src --out docs_md --only .md,.docx
  python watch_md.py --in docs_src --out docs_md --dry-run

增量判据是输出目录里的 sha256 清单 ``.omni-watch-manifest.json``：
  - 新增 / 内容变更的源文件才重跑转换，未变跳过；
  - 源文件删除时删除对应输出（``--keep-deleted`` 保留输出）；
  - 单个文件转换失败记入 errors 不中断整轮，下一轮自动重试；
  - ``--dry-run`` 只报告将做什么，不写任何文件；
  - Ctrl+C 优雅退出，退出前把清单写盘。
"""
import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

MANIFEST_NAME = ".omni-watch-manifest.json"
MANIFEST_VERSION = 1
DEFAULT_EXTS = (".md", ".docx", ".pptx", ".pdf")


class WatchError(Exception):
    """可预期的配置 / 目录错误：打印一行原因后以非零码退出。"""


def normalize_markdown(text):
    """统一换行（CRLF/CR → LF）、去 BOM、非空内容补尾部换行。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text and not text.endswith("\n"):
        text += "\n"
    return text


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_exts(value):
    if value is None:
        return set(DEFAULT_EXTS)
    exts = set()
    for part in value.split(","):
        part = part.strip().lower()
        if not part:
            continue
        if not part.startswith("."):
            part = "." + part
        exts.add(part)
    if not exts:
        raise WatchError("--only 不能为空，示例：--only .md,.docx")
    return exts


def ensure_writable_dir(out_dir):
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as exc:
        raise WatchError("输出目录不可创建：%s（%s）" % (out_dir, exc))
    if not out_dir.is_dir():
        raise WatchError("输出路径不是目录：%s" % out_dir)
    probe = out_dir / (".omni-watch-probe.%d" % os.getpid())
    try:
        with open(probe, "w", encoding="utf-8") as f:
            f.write("")
    except OSError as exc:
        raise WatchError("输出目录不可写：%s（%s）" % (out_dir, exc))
    finally:
        try:
            if probe.exists():
                probe.unlink()
        except OSError:
            pass


def load_manifest(path):
    if not path.is_file():
        return {"version": MANIFEST_VERSION, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        sys.stderr.write("[警告] 清单损坏，按空清单处理：%s（%s）\n" % (path, exc))
        return {"version": MANIFEST_VERSION, "files": {}}
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        sys.stderr.write("[警告] 清单缺少 files 字段，按空清单处理：%s\n" % path)
        return {"version": MANIFEST_VERSION, "files": {}}
    clean = {}
    for rel, entry in files.items():
        if isinstance(rel, str) and isinstance(entry, dict) and isinstance(entry.get("sha256"), str):
            clean[rel] = entry
    return {"version": MANIFEST_VERSION, "files": clean}


def save_manifest(path, files):
    payload = {"version": MANIFEST_VERSION, "files": files}
    tmp = path.with_name(path.name + ".tmp.%d" % os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def scan_sources(in_dir, exts, out_dir):
    out_resolved = out_dir.resolve()
    found = {}
    for root, dirs, files in os.walk(in_dir):
        root_path = Path(root)
        dirs[:] = sorted(
            d for d in dirs if (root_path / d).resolve() != out_resolved)
        for name in sorted(files):
            p = root_path / name
            if p.name == MANIFEST_NAME:
                continue
            if p.suffix.lower() not in exts:
                continue
            found[p.relative_to(in_dir).as_posix()] = p
    return found


def output_rel_for(rel):
    return Path(rel).with_suffix(".md").as_posix()


def convert_source(src_path, out_path, ext):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if ext == ".md":
        raw = src_path.read_bytes()
        text = normalize_markdown(raw.decode("utf-8-sig", errors="replace"))
        out_path.write_text(text, encoding="utf-8", newline="\n")
        return
    import convert
    rc = convert.run(str(src_path), out=str(out_path), do_clean=True, do_gate=False)
    if rc != 0:
        raise RuntimeError("convert 返回退出码 %s" % rc)


def run_round(in_dir, out_dir, manifest, exts, dry_run=False, keep_deleted=False):
    report = {"added": [], "changed": [], "removed": [], "skipped": [], "errors": []}
    files = manifest["files"]
    sources = scan_sources(in_dir, exts, out_dir)

    for rel in sorted(files):
        if Path(rel).suffix.lower() not in exts:
            continue
        if rel in sources:
            continue
        entry = files[rel]
        out_rel = entry.get("out") or output_rel_for(rel)
        report["removed"].append(rel)
        if dry_run:
            continue
        if not keep_deleted:
            target = out_dir / out_rel
            try:
                if target.is_file():
                    target.unlink()
            except OSError as exc:
                report["errors"].append(
                    {"path": rel, "error": "删除输出失败：%s" % exc})
                continue
        files.pop(rel, None)

    for rel in sorted(sources):
        src_path = sources[rel]
        ext = src_path.suffix.lower()
        out_rel = output_rel_for(rel)
        out_path = out_dir / out_rel
        try:
            before = file_sha256(src_path)
        except OSError as exc:
            report["errors"].append(
                {"path": rel, "error": "读取源文件失败：%s" % exc})
            continue
        old = files.get(rel)
        old_hash = old.get("sha256") if isinstance(old, dict) else None
        if old_hash == before and out_path.is_file():
            report["skipped"].append(rel)
            continue
        if old is None:
            report["added"].append(rel)
        else:
            report["changed"].append(rel)
        if dry_run:
            continue
        try:
            convert_source(src_path, out_path, ext)
        except Exception as exc:
            report["errors"].append({"path": rel, "error": str(exc)})
            continue
        try:
            after = file_sha256(src_path)
        except OSError as exc:
            report["errors"].append(
                {"path": rel, "error": "转换后源文件不可读：%s" % exc})
            continue
        if after != before:
            report["errors"].append(
                {"path": rel, "error": "源文件在转换期间被修改，留待下一轮重试"})
            continue
        try:
            size = src_path.stat().st_size
        except OSError:
            size = None
        files[rel] = {
            "sha256": before,
            "out": out_rel,
            "size": size,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    return report


def emit_report(report, as_json):
    if as_json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print("[watch] 新增 %d / 变更 %d / 删除 %d / 跳过 %d / 错误 %d" % (
            len(report["added"]), len(report["changed"]), len(report["removed"]),
            len(report["skipped"]), len(report["errors"])))
    sys.stdout.flush()


def persist_manifest(manifest_path, manifest):
    try:
        save_manifest(manifest_path, manifest["files"])
        return None
    except OSError as exc:
        return "清单写入失败：%s（%s）" % (manifest_path, exc)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="监听目录增量转换：源文件增改删时自动重跑转换（sha256 清单）")
    ap.add_argument("--in", dest="in_dir", required=True, help="源目录（递归扫描）")
    ap.add_argument("--out", dest="out_dir", required=True, help="输出目录")
    ap.add_argument("--interval", type=float, default=5.0, help="轮询间隔秒数（默认 5）")
    ap.add_argument("--once", action="store_true", help="只扫描一轮就退出（CI / 脚本可用）")
    ap.add_argument("--only", default=None,
                    help="只处理这些扩展名（逗号分隔，默认 .md,.docx,.pptx,.pdf）")
    ap.add_argument("--json", action="store_true", help="每轮输出 JSON 报告")
    ap.add_argument("--dry-run", action="store_true", help="只报告将做什么，不写文件")
    ap.add_argument("--keep-deleted", action="store_true",
                    help="源文件删除时保留对应输出（默认删除）")
    a = ap.parse_args(argv)

    in_dir = Path(a.in_dir)
    out_dir = Path(a.out_dir)
    if not in_dir.is_dir():
        sys.stderr.write("[错误] 源目录不存在或不是目录：%s\n" % in_dir)
        return 2
    try:
        exts = parse_exts(a.only)
    except WatchError as exc:
        sys.stderr.write("[错误] %s\n" % exc)
        return 2
    if out_dir.exists() and not out_dir.is_dir():
        sys.stderr.write("[错误] 输出路径不是目录：%s\n" % out_dir)
        return 2
    if not a.dry_run:
        try:
            ensure_writable_dir(out_dir)
        except WatchError as exc:
            sys.stderr.write("[错误] %s\n" % exc)
            return 2
    if not a.once and a.interval < 0:
        sys.stderr.write("[错误] --interval 不能为负数\n")
        return 2

    manifest_path = out_dir / MANIFEST_NAME
    manifest = load_manifest(manifest_path)
    exit_code = 0
    last_errors = 0
    try:
        while True:
            report = run_round(in_dir, out_dir, manifest, exts,
                               dry_run=a.dry_run, keep_deleted=a.keep_deleted)
            emit_report(report, a.json)
            last_errors = len(report["errors"])
            if not a.dry_run:
                err = persist_manifest(manifest_path, manifest)
                if err:
                    sys.stderr.write("[错误] %s\n" % err)
                    exit_code = 2
            if a.once:
                if exit_code == 0 and last_errors:
                    exit_code = 1
                break
            time.sleep(a.interval)
    except KeyboardInterrupt:
        sys.stderr.write("\n[watch] 收到中断，保存清单后退出。\n")
    finally:
        if not a.dry_run:
            err = persist_manifest(manifest_path, manifest)
            if err:
                sys.stderr.write("[错误] %s\n" % err)
                if exit_code == 0:
                    exit_code = 2
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
