# -*- coding: utf-8 -*-
"""Markdown 与图片资源离线打包导出与哈希校验（bundle_export）。

把 Markdown 目录及其引用的图片/本地资源打包成单个 ZIP，并生成逐文件 SHA-256
校验清单 checksums.json；支持 --verify 只读核验 ZIP 与清单是否完全一致。
纯标准库实现，不联网、不修改输入文件。

用法：
  bundle_export <DIR> [-o FILE] [--ext .md,.markdown] [--asset-ext ...]
                 [--no-assets] [--all-assets] [--recursive|--no-recursive]
                 [--ignore GLOB]... [--level 0|1|6|9] [--checksums FILE] [--json]
  bundle_export --verify ZIP [--checksums FILE] [--json]
"""
import argparse
import fnmatch
import hashlib
import json
import os
import pathlib
import posixpath
import re
import stat
import sys
import tempfile
import urllib.parse
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


DEFAULT_DOC_EXTS = (".md", ".markdown")
DEFAULT_ASSET_EXTS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".ico", ".pdf",
)
CHECKSUMS_NAME = "checksums.json"
OUTPUT_DIR_NAME = "_bundle_export"
CHUNK_SIZE = 1024 * 1024
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HTML_IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_HTML_SRC_RE = re.compile(
    r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE)
_REF_DEF_RE = re.compile(
    r"""^ {0,3}\[([^\]]+)\]:[ \t]*(?:<([^>]+)>|(\S+))""", re.MULTILINE)


class BundleError(Exception):
    """可预期的用户输入/IO 错误：中文提示，退出码 1。"""


def warn(msg):
    sys.stderr.write("[警告] %s\n" % msg)


def fail(msg):
    sys.stderr.write("[错误] %s\n" % msg)


def parse_exts(value, defaults):
    if value is None:
        return tuple(defaults)
    out = []
    for item in str(value).split(","):
        item = item.strip().lower()
        if not item:
            continue
        if not item.startswith("."):
            item = "." + item
        if item not in out:
            out.append(item)
    return tuple(out)


def ext_of(rel):
    name = rel.rsplit("/", 1)[-1]
    if "." not in name or name.startswith("."):
        return ""
    return "." + name.rsplit(".", 1)[-1].lower()


def is_ignored(rel, ignores):
    if not ignores:
        return False
    parts = rel.split("/")
    targets = [rel, rel + "/"]
    for i in range(1, len(parts)):
        prefix = "/".join(parts[:i])
        targets.append(prefix)
        targets.append(prefix + "/")
    for pat in ignores:
        if not pat:
            continue
        pat = pat.replace("\\", "/")
        for target in targets:
            if fnmatch.fnmatchcase(target, pat):
                return True
    return False


def path_skipped(rel, ignores):
    for part in rel.split("/"):
        if part == ".git" or part.startswith("_"):
            return True
    return is_ignored(rel, ignores)


def is_excluded_rel(rel, excluded_files, excluded_dirs):
    if rel in excluded_files:
        return True
    for d in excluded_dirs:
        if rel == d or rel.startswith(d + "/"):
            return True
    return False


def safe_regular(root, rel):
    """确认 rel 在 root 内、路径中无符号链接、末级为普通文件；否则返回 None。"""
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts:
        return None
    cur = root
    st = None
    for part in parts:
        cur = cur / part
        try:
            st = os.lstat(cur)
        except OSError:
            return None
        if stat.S_ISLNK(st.st_mode):
            return None
    if st is None or not stat.S_ISREG(st.st_mode):
        return None
    return st


def strip_code(text):
    """去掉围栏代码块与行内代码，避免把示例里的链接当真实引用。"""
    lines = text.splitlines(keepends=True)
    kept = []
    fence_char = ""
    fence_len = 0
    for line in lines:
        stripped = line.rstrip("\r\n")
        if fence_char:
            m = re.match(r"^ {0,3}(%s{%d,})\s*$" % (re.escape(fence_char), fence_len), stripped)
            if m:
                fence_char = ""
                fence_len = 0
            kept.append("\n" if line.endswith(("\n", "\r")) else "")
            continue
        m = _FENCE_RE.match(stripped)
        if m:
            marker = m.group(1)
            fence_char = marker[0]
            fence_len = len(marker)
            kept.append("\n" if line.endswith(("\n", "\r")) else "")
            continue
        kept.append(line)
    cleaned = "".join(kept)

    out = []
    i = 0
    n = len(cleaned)
    while i < n:
        if cleaned[i] != "`":
            out.append(cleaned[i])
            i += 1
            continue
        j = i
        while j < n and cleaned[j] == "`":
            j += 1
        run = j - i
        delim = "`" * run
        k = cleaned.find(delim, j)
        if k == -1:
            out.append(cleaned[i:j])
            i = j
        else:
            out.append(" " * (k + run - i))
            i = k + run
    return "".join(out)


def parse_link_destination(text, pos):
    """从 '](' 之后的 pos 位置解析链接目标（支持括号配平、<...> 空格与 title）。"""
    n = len(text)
    while pos < n and text[pos] in " \t\r\n":
        pos += 1
    if pos >= n:
        return ""
    if text[pos] == "<":
        end = text.find(">", pos + 1)
        if end == -1:
            return ""
        return text[pos + 1:end]
    buf = []
    depth = 0
    while pos < n:
        ch = text[pos]
        if ch == "\\" and pos + 1 < n:
            buf.append(ch)
            buf.append(text[pos + 1])
            pos += 2
            continue
        if ch == "(":
            depth += 1
            buf.append(ch)
            pos += 1
            continue
        if ch == ")":
            if depth == 0:
                break
            depth -= 1
            buf.append(ch)
            pos += 1
            continue
        if ch in " \t\r\n":
            break
        buf.append(ch)
        pos += 1
    return "".join(buf)


def extract_targets(text):
    cleaned = strip_code(text)
    targets = []
    idx = 0
    while True:
        k = cleaned.find("](", idx)
        if k == -1:
            break
        idx = k + 2
        target = parse_link_destination(cleaned, idx)
        if target:
            targets.append(target)
    for m in _HTML_IMG_RE.finditer(cleaned):
        sm = _HTML_SRC_RE.search(m.group(0))
        if sm:
            val = sm.group(1) if sm.group(1) is not None else (
                sm.group(2) if sm.group(2) is not None else sm.group(3))
            if val:
                targets.append(val)
    for m in _REF_DEF_RE.finditer(cleaned):
        val = m.group(2) if m.group(2) is not None else m.group(3)
        if val:
            targets.append(val)
    return targets


def resolve_ref(raw, doc_rel):
    """返回 (rel, status)。status: None 正常 / 'external' / 'escape'。"""
    s = str(raw).strip()
    if not s:
        return None, None
    s = s.replace("\\", "/")
    if _DRIVE_RE.match(s):
        return None, "escape"
    try:
        split = urllib.parse.urlsplit(s)
    except ValueError:
        return None, None
    if split.scheme or split.netloc:
        return None, "external"
    path = urllib.parse.unquote(split.path)
    if not path or path.startswith("#"):
        return None, None
    if path.startswith("/"):
        return None, "escape"
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(doc_rel), path))
    if joined == ".":
        return None, None
    if joined == ".." or joined.startswith("../") or _DRIVE_RE.match(joined):
        return None, "escape"
    return joined, None


def walk_tree(root, recursive, ignores, excluded_files, excluded_dirs):
    docs = []
    all_assets = []

    def _scan(abs_dir, rel_dir, is_root):
        try:
            entries = list(os.scandir(abs_dir))
        except PermissionError as exc:
            if is_root:
                raise BundleError("目录无读权限：%s" % root) from exc
            warn("跳过无权限目录：%s（%s）" % (rel_dir, exc))
            return
        except OSError as exc:
            if is_root:
                raise BundleError("无法读取目录：%s（%s）" % (root, exc)) from exc
            warn("跳过无法读取的目录：%s（%s）" % (rel_dir, exc))
            return
        entries.sort(key=lambda e: e.name)
        for entry in entries:
            rel = entry.name if not rel_dir else rel_dir + "/" + entry.name
            rel = rel.replace(os.sep, "/")
            try:
                if entry.is_symlink():
                    warn("跳过符号链接：%s" % rel)
                    continue
            except OSError:
                continue
            try:
                st = os.lstat(entry.path)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                if path_skipped(rel, ignores) or is_excluded_rel(rel, excluded_files, excluded_dirs):
                    continue
                if recursive:
                    _scan(entry.path, rel, False)
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if path_skipped(rel, ignores) or is_excluded_rel(rel, excluded_files, excluded_dirs):
                continue
            ext = ext_of(rel)
            docs.append((rel, ext))
            all_assets.append((rel, ext))

    _scan(root, "", True)
    return docs, all_assets


def collect_files(root, out_abs, doc_exts, asset_exts, no_assets, all_assets,
                  recursive, ignores):
    excluded_files = set()
    excluded_dirs = set()
    try:
        out_rel = out_abs.relative_to(root).as_posix()
    except ValueError:
        out_rel = None
    if out_rel:
        excluded_files.add(out_rel)
        parent = posixpath.dirname(out_rel)
        if parent and parent != ".":
            excluded_dirs.add(parent)

    docs_found, assets_found = walk_tree(root, recursive, ignores, excluded_files, excluded_dirs)

    selected = {}
    doc_rels = []
    for rel, ext in docs_found:
        if ext not in doc_exts:
            continue
        st = safe_regular(root, rel)
        if st is None:
            continue
        doc_rels.append(rel)
        selected[rel] = "doc"
    doc_rels = sorted(doc_rels)

    if not no_assets:
        if all_assets:
            for rel, ext in assets_found:
                if ext in asset_exts:
                    st = safe_regular(root, rel)
                    if st is not None:
                        selected.setdefault(rel, "asset")

        asset_ext_set = set(asset_exts)
        for doc_rel in doc_rels:
            abs_path = root / doc_rel
            try:
                raw = abs_path.read_bytes()
            except OSError as exc:
                warn("跳过无法读取的文档：%s（%s）" % (doc_rel, exc))
                continue
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                warn("跳过非 UTF-8 文档：%s" % doc_rel)
                selected.pop(doc_rel, None)
                continue
            for target in extract_targets(text):
                resolved, status = resolve_ref(target, doc_rel)
                if status == "external":
                    warn("忽略外部链接：%s（文档 %s）" % (target, doc_rel))
                    continue
                if status == "escape":
                    warn("忽略越界引用：%s（文档 %s）" % (target, doc_rel))
                    continue
                if not resolved:
                    continue
                ext = ext_of(resolved)
                if ext not in asset_ext_set:
                    continue
                if path_skipped(resolved, ignores) or is_excluded_rel(resolved, excluded_files, excluded_dirs):
                    warn("忽略被排除的资源引用：%s（文档 %s）" % (resolved, doc_rel))
                    continue
                st = safe_regular(root, resolved)
                if st is None:
                    warn("引用不存在或不是普通文件：%s（文档 %s）" % (resolved, doc_rel))
                    continue
                selected.setdefault(resolved, "asset")

    order = sorted(selected.keys())
    if no_assets:
        return [(rel, selected[rel]) for rel in order if selected[rel] == "doc"]
    return [(rel, selected[rel]) for rel in order]


def make_zipinfo(arcname):
    zi = zipfile.ZipInfo(filename=arcname, date_time=(1980, 1, 1, 0, 0, 0))
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.create_system = 3
    zi.external_attr = (0o100644 & 0xFFFF) << 16
    return zi


def encode_manifest(payload):
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def build_bundle(root, files, out_abs, level, checksums_out):
    entries = []
    total_bytes = 0
    docs = 0
    assets = 0
    parent = out_abs.parent
    if parent.exists() and not parent.is_dir():
        raise BundleError("输出路径的父目录不是目录：%s" % parent)
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BundleError("无法创建输出目录：%s（%s）" % (parent, exc)) from exc

    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".bundle_export_", suffix=".tmp", dir=str(parent))
    os.close(tmp_fd)
    tmp_path = None
    checksums_tmp = None
    try:
        tmp_path = pathlib.Path(tmp_name)
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=level, allowZip64=True) as zf:
            for rel, kind in files:
                abs_file = root / rel
                st = safe_regular(root, rel)
                if st is None:
                    raise BundleError("打包过程中文件不可用：%s" % rel)
                zi = make_zipinfo(rel)
                h = hashlib.sha256()
                size = 0
                force_zip64 = st.st_size >= (1 << 31)
                with abs_file.open("rb") as src, zf.open(zi, "w", force_zip64=force_zip64) as dst:
                    while True:
                        chunk = src.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        h.update(chunk)
                        size += len(chunk)
                        dst.write(chunk)
                entries.append({
                    "path": rel,
                    "sha256": h.hexdigest(),
                    "bytes": size,
                    "kind": kind,
                })
                total_bytes += size
                if kind == "doc":
                    docs += 1
                else:
                    assets += 1
            payload = {
                "algorithm": "sha256",
                "files": len(entries),
                "entries": entries,
            }
            manifest_bytes = encode_manifest(payload)
            zf.writestr(make_zipinfo(CHECKSUMS_NAME), manifest_bytes,
                        compress_type=zipfile.ZIP_DEFLATED, compresslevel=level)
        if checksums_out is not None:
            cparent = checksums_out.parent
            if cparent.exists() and not cparent.is_dir():
                raise BundleError("校验清单的父目录不是目录：%s" % cparent)
            cparent.mkdir(parents=True, exist_ok=True)
            cfd, cname = tempfile.mkstemp(prefix=".checksums_", suffix=".tmp", dir=str(cparent))
            try:
                with os.fdopen(cfd, "wb") as cf:
                    cf.write(manifest_bytes)
                checksums_tmp = cname
            except Exception:
                try:
                    os.remove(cname)
                except OSError:
                    pass
                raise
        os.replace(tmp_path, out_abs)
        tmp_path = None
        if checksums_tmp is not None:
            os.replace(checksums_tmp, checksums_out)
            checksums_tmp = None
    finally:
        for leftover in (tmp_path, checksums_tmp):
            if leftover is not None:
                try:
                    os.remove(leftover)
                except OSError:
                    pass
    return {
        "zip": str(out_abs),
        "files": len(entries),
        "docs": docs,
        "assets": assets,
        "bytes": total_bytes,
        "checksums": str(checksums_out) if checksums_out is not None else CHECKSUMS_NAME,
    }


def is_unsafe_arcname(name):
    if not name:
        return True
    if name.startswith("/") or name.startswith("\\") or _DRIVE_RE.match(name):
        return True
    norm = name.replace("\\", "/")
    if _DRIVE_RE.match(norm):
        return True
    for part in norm.split("/"):
        if part == "..":
            return True
    return False


def load_manifest_from_text(text, source):
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise BundleError("校验清单不是合法 JSON：%s（%s）" % (source, exc)) from exc
    if not isinstance(data, dict):
        raise BundleError("校验清单格式非法：%s" % source)
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise BundleError("校验清单缺少 entries 列表：%s" % source)
    validated = []
    for i, item in enumerate(entries):
        if not isinstance(item, dict):
            raise BundleError("校验清单第 %d 条不是对象：%s" % (i + 1, source))
        path = item.get("path")
        sha = item.get("sha256")
        size = item.get("bytes")
        if not isinstance(path, str) or not isinstance(sha, str):
            raise BundleError("校验清单第 %d 条缺少 path/sha256：%s" % (i + 1, source))
        if not isinstance(size, int) or isinstance(size, bool):
            raise BundleError("校验清单第 %d 条 bytes 非法：%s" % (i + 1, source))
        validated.append({"path": path, "sha256": sha.lower(), "bytes": size})
    return validated


def verify_bundle(zip_arg, checksums_arg):
    zip_path = os.path.abspath(zip_arg)
    if not os.path.exists(zip_path):
        raise BundleError("ZIP 不存在：%s" % zip_arg)
    if not os.path.isfile(zip_path):
        raise BundleError("ZIP 路径不是文件：%s" % zip_arg)
    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile as exc:
        raise BundleError("ZIP 已损坏或格式非法：%s（%s）" % (zip_arg, exc)) from exc
    except OSError as exc:
        raise BundleError("无法读取 ZIP：%s（%s）" % (zip_arg, exc)) from exc

    with zf:
        infos = {}
        all_names = []
        for info in zf.infolist():
            all_names.append(info.filename)
            if info.filename.endswith("/"):
                continue
            infos[info.filename] = info
        if checksums_arg is not None:
            cpath = os.path.abspath(checksums_arg)
            if not os.path.isfile(cpath):
                raise BundleError("校验清单不存在：%s" % checksums_arg)
            try:
                with open(cpath, "r", encoding="utf-8-sig") as fh:
                    manifest_text = fh.read()
            except OSError as exc:
                raise BundleError("无法读取校验清单：%s（%s）" % (checksums_arg, exc)) from exc
            except UnicodeDecodeError as exc:
                raise BundleError("校验清单不是 UTF-8：%s（%s）" % (checksums_arg, exc)) from exc
            entries = load_manifest_from_text(manifest_text, checksums_arg)
        else:
            if CHECKSUMS_NAME not in infos:
                raise BundleError("ZIP 中缺少 %s：%s" % (CHECKSUMS_NAME, zip_arg))
            try:
                raw_manifest = zf.read(infos[CHECKSUMS_NAME])
            except Exception as exc:
                raise BundleError("无法读取 ZIP 内 %s：%s（%s）" % (CHECKSUMS_NAME, zip_arg, exc)) from exc
            try:
                manifest_text = raw_manifest.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise BundleError("ZIP 内 %s 不是 UTF-8：%s" % (CHECKSUMS_NAME, zip_arg)) from exc
            entries = load_manifest_from_text(manifest_text, CHECKSUMS_NAME + "（ZIP 内）")

        unsafe = set()
        for name in all_names:
            if is_unsafe_arcname(name):
                unsafe.add(name.rstrip("/") if name.endswith("/") else name)
        manifest_map = {}
        for item in entries:
            p = item["path"]
            if is_unsafe_arcname(p):
                unsafe.add(p)
                continue
            manifest_map[p] = item

        zip_paths = set(infos.keys()) - {CHECKSUMS_NAME}
        for name in unsafe:
            zip_paths.discard(name)

        mismatches = []
        checked = 0
        for p in sorted(manifest_map.keys()):
            item = manifest_map[p]
            if p not in infos:
                continue
            info = infos[p]
            try:
                h = hashlib.sha256()
                size = 0
                with zf.open(info) as fh:
                    while True:
                        chunk = fh.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        h.update(chunk)
                        size += len(chunk)
            except Exception:
                mismatches.append(p)
                checked += 1
                continue
            checked += 1
            if h.hexdigest() != item["sha256"] or size != item["bytes"]:
                mismatches.append(p)
        missing = sorted(set(manifest_map.keys()) - zip_paths)
        extra = sorted(zip_paths - set(manifest_map.keys()))
        unsafe_list = sorted(unsafe)
        ok = not (mismatches or missing or extra or unsafe_list)
        return {
            "ok": ok,
            "zip": str(zip_path),
            "checked": checked,
            "mismatches": sorted(mismatches),
            "missing": missing,
            "extra": extra,
            "unsafe": unsafe_list,
        }


def print_human_verify(result):
    state = "通过" if result["ok"] else "失败"
    print("[校验%s] %s（核对 %d 条）" % (state, result["zip"], result["checked"]))
    for label, key in (("哈希不一致", "mismatches"), ("缺失", "missing"),
                       ("多余", "extra"), ("不安全路径", "unsafe")):
        for item in result[key]:
            print("  %s: %s" % (label, item))


def run_verify(args):
    result = verify_bundle(args.verify, args.checksums)
    if args.json:
        sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    else:
        print_human_verify(result)
    return 0 if result["ok"] else 1


def run_pack(args):
    if not args.dir:
        raise BundleError("缺少待打包目录 <DIR>（或使用 --verify ZIP）")
    if args.level not in ((0, "0", 1, "1", 6, "6", 9, "9")):
        raise BundleError("--level 只支持 0 / 1 / 6 / 9，收到：%s" % args.level)
    level = int(args.level)
    root = os.path.abspath(args.dir)
    if not os.path.exists(root):
        raise BundleError("目录不存在：%s" % args.dir)
    if not os.path.isdir(root):
        raise BundleError("不是目录：%s" % args.dir)
    root_path = pathlib.Path(root).resolve()

    doc_exts = parse_exts(args.ext, DEFAULT_DOC_EXTS)
    asset_exts = parse_exts(args.asset_ext, DEFAULT_ASSET_EXTS)
    ignores = args.ignore or []

    if args.out:
        if args.out.endswith(("/", "\\")):
            raise BundleError("--out 指向已有目录：%s" % args.out)
        out_abs = pathlib.Path(os.path.abspath(args.out))
        if out_abs.exists() and out_abs.is_dir():
            raise BundleError("--out 指向已有目录：%s" % args.out)
    else:
        root_name = root_path.name or "bundle"
        out_abs = root_path / OUTPUT_DIR_NAME / (root_name + ".zip")

    checksums_out = None
    if args.checksums:
        checksums_out = pathlib.Path(os.path.abspath(args.checksums))
        if checksums_out.exists() and checksums_out.is_dir():
            raise BundleError("--checksums 指向已有目录：%s" % args.checksums)

    files = collect_files(
        root_path, out_abs, doc_exts, asset_exts,
        bool(args.no_assets), bool(args.all_assets), bool(args.recursive), ignores)
    result = build_bundle(root_path, files, out_abs, level, checksums_out)
    if args.json:
        sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    else:
        print("[完成] 打包 %d 个文件（文档 %d / 资源 %d，共 %d 字节） -> %s"
              % (result["files"], result["docs"], result["assets"],
                 result["bytes"], result["zip"]))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(
        prog="bundle_export",
        description="Markdown 与图片/本地资源离线打包为 ZIP，并生成/校验 SHA-256 清单。")
    ap.add_argument("dir", nargs="?", default=None, help="待打包的 Markdown 目录")
    ap.add_argument("--verify", default=None, metavar="ZIP", help="校验已有 ZIP 与清单")
    ap.add_argument("--out", "-o", default=None, metavar="FILE",
                    help="输出 ZIP 路径（默认 <DIR>/_bundle_export/<root_name>.zip）")
    ap.add_argument("--ext", default=None, metavar=".md,.markdown",
                    help="文档扩展名（逗号分隔，默认 .md,.markdown）")
    ap.add_argument("--asset-ext", default=None, metavar=".png,.jpg,...",
                    help="资源扩展名（逗号分隔）")
    ap.add_argument("--no-assets", action="store_true", help="只收集文档，不收集资源")
    ap.add_argument("--all-assets", action="store_true", help="收集目录下所有匹配资源扩展名的文件")
    ap.add_argument("--recursive", action=argparse.BooleanOptionalAction, default=True,
                    help="递归扫描子目录（默认开启，--no-recursive 关闭）")
    ap.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                    help="忽略相对路径 glob（可重复）")
    ap.add_argument("--level", default="6", help="ZIP 压缩级别 0 / 1 / 6 / 9（默认 6）")
    ap.add_argument("--checksums", default=None, metavar="FILE",
                    help="校验清单路径：打包时另存外部清单；校验时覆盖 ZIP 内清单")
    ap.add_argument("--json", action="store_true", help="stdout 输出单行 JSON，日志走 stderr")
    return ap


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.verify is not None:
            if args.dir:
                raise BundleError("使用 --verify 时不要同时指定 <DIR>")
            return run_verify(args)
        return run_pack(args)
    except BundleError as exc:
        fail(str(exc))
        return 1
    except KeyboardInterrupt:
        fail("已中断")
        return 130
    except OSError as exc:
        fail("文件操作失败：%s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
