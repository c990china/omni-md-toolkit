#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线 SQLite FTS5 全文索引（纯标准库，无第三方依赖）。

把 Markdown 语料导出为单个 SQLite 数据库并建立 FTS5 全文索引，支持按 sha256
增量更新、关键词检索与索引统计。

用法：
  python scripts/fts_index.py build "docs" --recursive
  python scripts/fts_index.py build "docs" --db idx.sqlite3 --json
  python scripts/fts_index.py query "全文检索 keyword" --db idx.sqlite3 --top 5
  python scripts/fts_index.py stats --db idx.sqlite3 --json

退出码：0 成功（含无命中 / 空目录）；1 输入、数据库或环境错误。
"""
import argparse
import datetime
import fnmatch
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_EXTS = (".md", ".markdown")
DEFAULT_DB_NAME = ".fts_index.sqlite3"
DEFAULT_BATCH = 200
DEFAULT_SNIPPET = 120
CJK_RANGE = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
TOKEN_RE = re.compile(f"[{CJK_RANGE}]+|[^\\W{CJK_RANGE}]+", re.UNICODE)
H1_RE = re.compile(r"^#\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(```+|~~~+)")


class UserError(Exception):
    """可直接展示给用户的中文错误。"""


class ChineseArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, f"错误：{message}\n")


# ---------------------------------------------------------------- 分词

def _is_cjk(ch):
    code = ord(ch)
    return (0x3400 <= code <= 0x4DBF or 0x4E00 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF)


def tokenize(text):
    """英文/数字按 \\w+ 小写切词；连续中文串按字符 bigram 切分。"""
    tokens = []
    for match in TOKEN_RE.finditer(text or ""):
        chunk = match.group(0)
        if _is_cjk(chunk[0]):
            if len(chunk) == 1:
                tokens.append(chunk)
            else:
                for i in range(len(chunk) - 1):
                    tokens.append(chunk[i:i + 2])
        else:
            tokens.append(chunk.lower())
    return tokens


def build_match_expression(query, match_mode):
    tokens = tokenize(query)
    if not tokens:
        return ""
    joiner = " AND " if match_mode == "all" else " OR "
    parts = []
    for token in tokens:
        escaped = token.replace('"', '""')
        parts.append(f'"{escaped}"')
    return joiner.join(parts)


# ---------------------------------------------------------------- 文件与文本

def extract_title(text, fallback):
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = H1_RE.match(line)
        if m:
            title = m.group(1).strip()
            if title:
                return title
    return fallback


def read_file_bytes(path):
    """流式读字节并计算 sha256，返回 (bytes, sha256)。"""
    hasher = hashlib.sha256()
    chunks = []
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            hasher.update(block)
            chunks.append(block)
    return b"".join(chunks), hasher.hexdigest()


def decode_markdown(data):
    """剥离 UTF-8 BOM 后严格解码；非法 UTF-8 抛 UnicodeDecodeError。"""
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8")


def parse_exts(raw):
    exts = set()
    for item in raw.split(","):
        item = item.strip().lower()
        if not item:
            continue
        if not item.startswith("."):
            item = "." + item
        exts.add(item)
    return exts or set(DEFAULT_EXTS)


def collect_files(root, recursive, exts, ignores):
    """收集候选文件，返回 [(相对 POSIX 路径, 绝对 Path), ...]，按相对路径排序。"""
    candidates = []
    if recursive:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                d for d in dirnames
                if d != ".git" and not d.startswith("_")
            )
            base = Path(dirpath)
            for name in filenames:
                p = base / name
                rel = p.relative_to(root).as_posix()
                candidates.append((rel, p))
    else:
        for p in root.iterdir():
            if p.is_file():
                candidates.append((p.name, p))
    selected = []
    for rel, p in candidates:
        if p.suffix.lower() not in exts:
            continue
        if any(fnmatch.fnmatchcase(rel, pat) for pat in ignores):
            continue
        selected.append((rel, p))
    selected.sort(key=lambda item: item[0])
    return selected


# ---------------------------------------------------------------- 数据库

def encode_uri_path(db_path):
    return quote(Path(db_path).resolve().as_posix(), safe="/:")


def open_readonly(db_path):
    db = Path(db_path)
    if not db.exists():
        raise UserError(f"数据库不存在：{db}")
    if db.is_dir():
        raise UserError(f"--db 指向目录：{db}")
    uri = f"file:{encode_uri_path(db)}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.execute("PRAGMA query_only = ON")
    except sqlite3.Error as exc:
        raise UserError(f"无法只读打开数据库：{exc}") from exc
    return conn


def validate_schema(conn):
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        ).fetchall()
    except sqlite3.DatabaseError as exc:
        raise UserError(f"数据库文件损坏或不是 SQLite 数据库：{exc}") from exc
    names = {row[0] for row in rows}
    missing = [t for t in ("documents", "docs_fts") if t not in names]
    if missing:
        raise UserError("数据库缺少索引表：" + "、".join(missing))
    return names


SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS documents ("
    "path TEXT PRIMARY KEY, title TEXT, sha256 TEXT, char_count INTEGER, "
    "mtime TEXT, body TEXT)",
    "CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5("
    "title UNINDEXED, path UNINDEXED, tokens, body UNINDEXED, "
    "tokenize='unicode61 remove_diacritics 2')",
    "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)",
)


def open_writable(db_path):
    db = Path(db_path)
    if db.exists() and db.is_dir():
        raise UserError(f"--db 指向目录：{db}")
    parent = db.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise UserError(f"无法创建数据库目录：{exc}") from exc
    existed = db.exists()
    try:
        conn = sqlite3.connect(str(db))
        conn.isolation_level = None
        conn.execute("BEGIN")
        for sql in SCHEMA_SQL:
            conn.execute(sql)
        conn.execute("COMMIT")
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        try:
            conn.close()
        except Exception:
            pass
        if not existed:
            try:
                db.unlink()
            except OSError:
                pass
        if "fts5" in msg:
            raise UserError("当前 SQLite 不支持 FTS5") from exc
        raise UserError(f"无法打开数据库：{exc}") from exc
    except sqlite3.DatabaseError as exc:
        try:
            conn.close()
        except Exception:
            pass
        raise UserError(f"数据库文件损坏或不是 SQLite 数据库：{exc}") from exc
    return conn


# ---------------------------------------------------------------- build

def insert_document(conn, rel_path, title, sha256, char_count, mtime, body, tokens):
    cur = conn.execute(
        "INSERT INTO documents(path, title, sha256, char_count, mtime, body) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (rel_path, title, sha256, char_count, mtime, body),
    )
    rowid = cur.lastrowid
    conn.execute(
        "INSERT INTO docs_fts(rowid, title, path, tokens, body) VALUES (?, ?, ?, ?, ?)",
        (rowid, title, rel_path, tokens, body),
    )


def delete_document(conn, rel_path):
    conn.execute(
        "DELETE FROM docs_fts WHERE rowid = "
        "(SELECT rowid FROM documents WHERE path = ?)",
        (rel_path,),
    )
    conn.execute("DELETE FROM documents WHERE path = ?", (rel_path,))


def cmd_build(args):
    root = Path(args.target)
    if not root.exists():
        raise UserError(f"目录不存在：{root}")
    if not root.is_dir():
        raise UserError(f"不是目录：{root}")
    db_path = Path(args.db) if args.db else root / DEFAULT_DB_NAME
    exts = parse_exts(args.ext)
    ignores = list(args.ignore or [])
    files = collect_files(root, args.recursive, exts, ignores)

    conn = open_writable(db_path)
    scanned = 0
    added = updated = unchanged = removed = 0
    try:
        conn.execute("BEGIN")
        old = dict(conn.execute("SELECT path, sha256 FROM documents").fetchall())
        current_paths = set()
        pending = 0

        for rel_path, abs_path in files:
            scanned += 1
            try:
                data, sha256 = read_file_bytes(abs_path)
            except OSError as exc:
                print(f"[警告] 无法读取，已跳过：{rel_path}（{exc}）", file=sys.stderr)
                continue
            old_sha = old.get(rel_path)
            if old_sha == sha256:
                unchanged += 1
                current_paths.add(rel_path)
                continue
            try:
                body = decode_markdown(data)
            except UnicodeDecodeError:
                print(f"[警告] 非 UTF-8 编码，已跳过：{rel_path}", file=sys.stderr)
                if old_sha is not None:
                    delete_document(conn, rel_path)
                    removed += 1
                    pending += 1
                continue
            current_paths.add(rel_path)
            fallback = Path(rel_path).stem
            title = extract_title(body, fallback)
            mtime = datetime.datetime.fromtimestamp(
                abs_path.stat().st_mtime, tz=datetime.timezone.utc
            ).isoformat(timespec="seconds")
            tokens = " ".join(tokenize(title + "\n" + body))
            if old_sha is None:
                insert_document(conn, rel_path, title, sha256, len(body), mtime, body, tokens)
                added += 1
            else:
                delete_document(conn, rel_path)
                insert_document(conn, rel_path, title, sha256, len(body), mtime, body, tokens)
                updated += 1
            pending += 1
            if args.batch > 0 and pending >= args.batch:
                conn.execute("COMMIT")
                conn.execute("BEGIN")
                pending = 0

        for rel_path in sorted(set(old) - current_paths):
            delete_document(conn, rel_path)
            removed += 1
            pending += 1
            if args.batch > 0 and pending >= args.batch:
                conn.execute("COMMIT")
                conn.execute("BEGIN")
                pending = 0

        built_at = datetime.datetime.now(tz=datetime.timezone.utc).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('last_built', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (built_at,),
        )
        conn.execute("COMMIT")
    except sqlite3.Error as exc:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        conn.close()
        raise UserError(f"构建索引失败：{exc}") from exc
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        conn.close()
        raise
    conn.close()

    result = {
        "scanned": scanned,
        "added": added,
        "updated": updated,
        "unchanged": unchanged,
        "removed": removed,
        "db": str(db_path),
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(
            f"扫描 {scanned} 个文件：新增 {added} / 更新 {updated} / "
            f"未变 {unchanged} / 删除 {removed}；数据库：{db_path}",
            file=sys.stderr,
        )
    return 0


# ---------------------------------------------------------------- query

def locate_hit(body, tokens):
    """返回命中位置（字符下标）与行号；找不到时回退到正文开头。"""
    lower = body.lower()
    best_pos = None
    for token in tokens:
        if not token:
            continue
        if _is_cjk(token[0]):
            pos = body.find(token)
            if pos == -1:
                pos = body.find(token)
        else:
            m = re.search(r"(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])",
                          lower)
            pos = m.start() if m else lower.find(token)
        if pos != -1 and (best_pos is None or pos < best_pos):
            best_pos = pos
    pos = 0 if best_pos is None else best_pos
    line = body.count("\n", 0, pos) + 1
    return pos, line


def make_snippet(body, tokens, length):
    if length <= 0 or not body:
        return ""
    pos, _ = locate_hit(body, tokens)
    half = max(0, (length - min(20, length // 3)) // 2)
    start = max(0, pos - half)
    end = min(len(body), start + length)
    if end - start < length:
        start = max(0, end - length)
    snippet = body[start:end]
    snippet = snippet.replace("\r", " ").replace("\n", " ").strip()
    return snippet[:length]


def cmd_query(args):
    if args.db is None:
        raise UserError("query 需要 --db 指定数据库文件")
    if args.top <= 0:
        raise UserError("--top 必须是正整数")
    if args.snippet <= 0:
        raise UserError("--snippet 必须是正整数")
    if args.target is None:
        raise UserError("缺少查询词 <QUERY>")

    query = args.target
    conn = open_readonly(args.db)
    try:
        validate_schema(conn)
        tokens = tokenize(query)
        match_expr = build_match_expression(query, args.match)
        hits = []
        if match_expr:
            try:
                rows = conn.execute(
                    "SELECT d.path, d.title, d.body, -bm25(docs_fts) AS score "
                    "FROM docs_fts JOIN documents d ON d.rowid = docs_fts.rowid "
                    "WHERE docs_fts MATCH ? ORDER BY score DESC, d.path ASC LIMIT ?",
                    (match_expr, args.top),
                ).fetchall()
            except sqlite3.Error as exc:
                raise UserError(f"查询失败：{exc}") from exc
            for rank, (path, title, body, score) in enumerate(rows, start=1):
                _, line = locate_hit(body or "", tokens)
                hits.append({
                    "rank": rank,
                    "score": round(float(score), 6),
                    "path": path,
                    "title": title or "",
                    "line": line,
                    "snippet": make_snippet(body or "", tokens, args.snippet),
                })
    finally:
        conn.close()

    payload = {
        "query": query,
        "match": args.match,
        "hits": hits,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    elif not hits:
        print("未找到")
    else:
        print("rank  score   path:line  snippet")
        for item in hits:
            location = f"{item['path']}:{item['line']}"
            print(f"{item['rank']:<4}  {item['score']:<7.4f}  {location}  {item['snippet']}")
    return 0


# ---------------------------------------------------------------- stats

def cmd_stats(args):
    if args.db is None:
        raise UserError("stats 需要 --db 指定数据库文件")
    db = Path(args.db)
    conn = open_readonly(db)
    try:
        names = validate_schema(conn)
        try:
            doc_count, total_chars = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(char_count), 0) FROM documents"
            ).fetchone()
        except sqlite3.DatabaseError as exc:
            raise UserError(f"数据库文件损坏或不是 SQLite 数据库：{exc}") from exc
        last_built = ""
        if "meta" in names:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = 'last_built'"
            ).fetchone()
            if row:
                last_built = row[0]
    finally:
        conn.close()

    payload = {
        "documents": int(doc_count),
        "total_chars": int(total_chars),
        "index_bytes": db.stat().st_size,
        "db": str(db),
        "last_built": last_built,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(f"文档数：{payload['documents']}")
        print(f"总字符：{payload['total_chars']}")
        print(f"索引字节：{payload['index_bytes']}")
        print(f"数据库：{payload['db']}")
        print(f"最近构建：{payload['last_built'] or '未知'}")
    return 0


# ---------------------------------------------------------------- CLI

def positive_int(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"必须是正整数：{value}")
    if number <= 0:
        raise argparse.ArgumentTypeError(f"必须是正整数：{value}")
    return number


def build_parser():
    ap = ChineseArgumentParser(
        prog="fts_index",
        description="离线 SQLite FTS5 全文索引：构建、增量更新、检索与统计（纯标准库）。",
    )
    ap.add_argument("action", choices=("build", "query", "stats"), help="动作。")
    ap.add_argument("target", nargs="?", default=None,
                    help="build 的目录 <DIR> 或 query 的查询词 <QUERY>。")
    ap.add_argument("--db", default=None, help="SQLite 数据库文件路径。")
    ap.add_argument("--recursive", dest="recursive", action="store_true", default=True,
                    help="递归扫描子目录（默认开启）。")
    ap.add_argument("--no-recursive", dest="recursive", action="store_false",
                    help="只扫描顶层目录。")
    ap.add_argument("--ext", default=",".join(DEFAULT_EXTS),
                    help="逗号分隔的扩展名（默认 .md,.markdown）。")
    ap.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                    help="按相对 POSIX 路径忽略匹配 GLOB，可重复。")
    ap.add_argument("--batch", type=positive_int, default=DEFAULT_BATCH,
                    help="每批提交的变更数（默认 200）。")
    ap.add_argument("--top", type=positive_int, default=10,
                    help="query 返回条数上限（默认 10）。")
    ap.add_argument("--match", choices=("any", "all"), default="any",
                    help="query 多词匹配方式：any（OR，默认）或 all（AND）。")
    ap.add_argument("--snippet", type=positive_int, default=DEFAULT_SNIPPET,
                    help="query 摘要长度（默认 120 字符）。")
    ap.add_argument("--json", action="store_true", help="输出单行结构化 JSON。")
    return ap


def main(argv=None):
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 1
    try:
        if args.action == "build":
            if args.target is None:
                raise UserError("build 缺少目录参数 <DIR>")
            return cmd_build(args)
        if args.action == "query":
            return cmd_query(args)
        return cmd_stats(args)
    except UserError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, UnicodeError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
