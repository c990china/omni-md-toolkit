# -*- coding: utf-8 -*-
"""离线 SQLite FTS5 全文索引 fts_index：构建 / 增量 / 查询 / 统计与边界。"""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys

import pytest
from conftest import SCRIPTS, load_script

fts_index = load_script("fts_index")


def has_fts5():
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        conn.close()


HAS_FTS5 = has_fts5()
needs_fts5 = pytest.mark.skipif(not HAS_FTS5, reason="当前 SQLite 不支持 FTS5")


def write(path, text, encoding="utf-8"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


def run(capsys, *argv):
    rc = fts_index.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def query_json(capsys, db, query, *extra):
    rc, out, err = run(capsys, "query", query, "--db", db, "--json", *extra)
    assert rc == 0, err
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 1
    return json.loads(lines[0])


@pytest.fixture
def corpus(tmp_path):
    root = tmp_path / "docs"
    write(root / "alpha.md", "# Alpha Guide\nHello World\nhello again\n")
    write(root / "sub" / "中文.md", "---\n# 全文检索指南\n\n这是中文检索的正文。\n")
    return root


# ---------------------------------------------------------------- build

@needs_fts5
def test_build_creates_tables_and_counts(corpus, capsys):
    rc, out, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    assert len(out.strip().splitlines()) == 1
    data = json.loads(out)
    assert data["scanned"] == 2
    assert data["added"] == 2
    assert data["updated"] == 0
    assert data["unchanged"] == 0
    assert data["removed"] == 0
    db = corpus / ".fts_index.sqlite3"
    assert data["db"] == str(db)
    assert db.is_file()

    conn = sqlite3.connect(str(db))
    try:
        docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        fts = conn.execute("SELECT COUNT(*) FROM docs_fts").fetchone()[0]
    finally:
        conn.close()
    assert docs == fts == 2


@needs_fts5
def test_build_extracts_title_h1_skipping_code_fence(corpus, capsys):
    path = corpus / "fence.md"
    write(path, "# Top Title\n\n```\n# not a heading\n```\n正文\n")
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"
    conn = sqlite3.connect(str(db))
    try:
        row = conn.execute(
            "SELECT title FROM documents WHERE path = ?", ("fence.md",)
        ).fetchone()
    finally:
        conn.close()
    assert row[0] == "Top Title"


@needs_fts5
def test_build_title_falls_back_to_stem(corpus, capsys):
    write(corpus / "no-heading.md", "只有正文没有一级标题\n")
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    conn = sqlite3.connect(str(corpus / ".fts_index.sqlite3"))
    try:
        row = conn.execute(
            "SELECT title FROM documents WHERE path = ?", ("no-heading.md",)
        ).fetchone()
    finally:
        conn.close()
    assert row[0] == "no-heading"


@needs_fts5
def test_build_explicit_db_creates_parent(corpus, tmp_path, capsys):
    db = tmp_path / "nested" / "dir" / "index.sqlite3"
    rc, _, err = run(capsys, "build", corpus, "--db", db, "--json")
    assert rc == 0, err
    assert db.is_file()


@needs_fts5
def test_search_chinese_and_english_titles(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"
    data = query_json(capsys, db, "Alpha")
    assert [h["path"] for h in data["hits"]] == ["alpha.md"]
    assert data["hits"][0]["title"] == "Alpha Guide"
    data = query_json(capsys, db, "全文检索")
    assert [h["path"] for h in data["hits"]] == ["sub/中文.md"]
    assert data["hits"][0]["title"] == "全文检索指南"


# ---------------------------------------------------------------- incremental

@needs_fts5
def test_incremental_update_delete_and_idempotent(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"

    rc, out, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["added"] == 0 and data["updated"] == 0 and data["removed"] == 0
    assert data["unchanged"] == 2

    write(corpus / "alpha.md", "# Alpha Guide\nfreshkeyword here\n")
    rc, out, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["updated"] == 1 and data["added"] == 0 and data["removed"] == 0
    assert query_json(capsys, db, "freshkeyword")["hits"]
    assert not query_json(capsys, db, "hello")["hits"]

    (corpus / "sub" / "中文.md").unlink()
    rc, out, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["removed"] == 1 and data["updated"] == 0 and data["added"] == 0
    assert not query_json(capsys, db, "全文检索")["hits"]

    rc, out, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["added"] == 0 and data["updated"] == 0 and data["removed"] == 0


@needs_fts5
def test_input_markdown_bytes_unchanged(corpus, capsys):
    target = corpus / "alpha.md"
    before = target.read_bytes()
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    rc, _, err = run(capsys, "query", "hello", "--db", corpus / ".fts_index.sqlite3")
    assert rc == 0, err
    assert target.read_bytes() == before


@needs_fts5
def test_batch_commit_small_batch(corpus, capsys):
    for i in range(5):
        write(corpus / f"extra{i}.md", f"# Extra {i}\nbody {i}\n")
    rc, out, err = run(capsys, "build", corpus, "--db", corpus / "idx.db",
                       "--batch", "2", "--json")
    assert rc == 0, err
    assert json.loads(out)["added"] == 7


# ---------------------------------------------------------------- query

@needs_fts5
def test_query_english_cjk_and_match_modes(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"

    assert query_json(capsys, db, "hello")["hits"]
    assert query_json(capsys, db, "检索指南")["hits"]

    data = query_json(capsys, db, "中文 hello", "--match", "any")
    assert len(data["hits"]) == 2
    assert data["match"] == "any"

    data = query_json(capsys, db, "中文 hello", "--match", "all")
    assert data["hits"] == []
    assert data["match"] == "all"


@needs_fts5
def test_query_top_and_rank_order(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"
    for i in range(4):
        write(corpus / f"hit{i}.md", f"# Hit {i}\nsharedtoken repeated\n")
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    data = query_json(capsys, db, "sharedtoken", "--top", "2")
    assert len(data["hits"]) == 2
    assert [h["rank"] for h in data["hits"]] == [1, 2]
    assert all(isinstance(h["score"], float) for h in data["hits"])


@needs_fts5
def test_query_operator_like_input_is_safe(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"
    for text in ('AND OR " * - :', 'NOT hello', 'hello"*', '""', '*', ':-'):
        data = query_json(capsys, db, text)
        assert isinstance(data["hits"], list)
    data = query_json(capsys, db, 'hello AND OR NOT * - :')
    assert data["hits"]


@needs_fts5
def test_query_snippet_and_line(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"

    data = query_json(capsys, db, "hello", "--snippet", "30")
    hit = data["hits"][0]
    assert hit["line"] == 2
    assert 0 < len(hit["snippet"]) <= 30
    assert "hello" in hit["snippet"].lower()

    data = query_json(capsys, db, "中文检索", "--snippet", "20")
    hit = data["hits"][0]
    assert hit["path"] == "sub/中文.md"
    assert 0 < len(hit["snippet"]) <= 20


@needs_fts5
def test_query_empty_and_punctuation_exit_zero(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"
    for text in ("", "   ", "!!!", "，。", "检"):
        data = query_json(capsys, db, text)
        assert isinstance(data["hits"], list)
    rc, out, err = run(capsys, "query", "", "--db", db)
    assert rc == 0 and "未找到" in out


@needs_fts5
def test_query_no_hit_exits_zero(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    rc, out, err = run(capsys, "query", "nosuchtokenzzz", "--db",
                       corpus / ".fts_index.sqlite3")
    assert rc == 0 and "未找到" in out
    data = query_json(capsys, corpus / ".fts_index.sqlite3", "nosuchtokenzzz")
    assert data["hits"] == []


# ---------------------------------------------------------------- stats / readability

@needs_fts5
def test_stats_json_fields_consistent(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"
    rc, out, err = run(capsys, "stats", "--db", db, "--json")
    assert rc == 0, err
    data = json.loads(out.strip())
    assert data["documents"] == 2
    assert data["total_chars"] > 0
    assert data["index_bytes"] == db.stat().st_size
    assert data["db"] == str(db)
    assert data["last_built"]

    conn = sqlite3.connect(str(db))
    try:
        total = conn.execute("SELECT SUM(char_count) FROM documents").fetchone()[0]
    finally:
        conn.close()
    assert data["total_chars"] == total


@needs_fts5
def test_query_and_stats_are_readonly_and_do_not_create_db(tmp_path, capsys):
    missing = tmp_path / "absent.sqlite3"
    rc, _, err = run(capsys, "query", "hello", "--db", missing)
    assert rc != 0
    assert not missing.exists()
    rc, _, err = run(capsys, "stats", "--db", missing)
    assert rc != 0
    assert not missing.exists()


@needs_fts5
def test_readonly_does_not_modify_db(corpus, capsys):
    rc, _, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    db = corpus / ".fts_index.sqlite3"
    before = db.read_bytes()
    rc, _, err = run(capsys, "query", "hello", "--db", db, "--json")
    assert rc == 0, err
    rc, _, err = run(capsys, "stats", "--db", db, "--json")
    assert rc == 0, err
    assert db.read_bytes() == before


@needs_fts5
def test_empty_dir_build_and_stats(corpus, tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    rc, out, err = run(capsys, "build", empty, "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["scanned"] == 0 and data["added"] == 0 and data["unchanged"] == 0
    db = empty / ".fts_index.sqlite3"
    rc, out, err = run(capsys, "stats", "--db", db, "--json")
    assert rc == 0, err
    stats = json.loads(out)
    assert stats["documents"] == 0 and stats["total_chars"] == 0


# ---------------------------------------------------------------- scanning rules

@needs_fts5
def test_recursive_default_and_no_recursive(corpus, capsys, tmp_path):
    nested_only = corpus / "sub" / "中文.md"
    assert nested_only.is_file()
    rc, out, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    assert json.loads(out)["added"] == 2

    rc, out, err = run(capsys, "build", corpus, "--db", tmp_path / "flat.db",
                       "--no-recursive", "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["scanned"] == 1 and data["added"] == 1


@needs_fts5
def test_ext_ignore_and_default_skipped_dirs(corpus, capsys):
    write(corpus / "notes.txt", "# Notes\nneedle in text\n")
    write(corpus / "_drafts" / "draft.md", "# Draft\nhiddenfromindex\n")
    write(corpus / ".git" / "README.md", "# Git\nhiddenfromindex\n")
    write(corpus / "sub" / "skip.draft.md", "# Skip\nignoredtoken\n")
    db = corpus / ".fts_index.sqlite3"
    rc, out, err = run(capsys, "build", corpus, "--ext", ".md,.markdown,.txt",
                       "--ignore", "*.draft.md", "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["added"] == 3
    assert query_json(capsys, db, "needle")["hits"]
    assert not query_json(capsys, db, "hiddenfromindex")["hits"]
    assert not query_json(capsys, db, "ignoredtoken")["hits"]


@needs_fts5
def test_ignore_matches_relative_posix_path(corpus, capsys):
    write(corpus / "archive" / "old.md", "# Old\narchivetoken\n")
    rc, out, err = run(capsys, "build", corpus, "--ignore", "archive/*", "--json")
    assert rc == 0, err
    assert not query_json(capsys, corpus / ".fts_index.sqlite3", "archivetoken")["hits"]


@needs_fts5
def test_bom_and_invalid_utf8_handling(corpus, capsys):
    write(corpus / "bom.md", "# 带BOM标题\nbomtoken\n")
    bom_path = corpus / "bom.md"
    bom_path.write_bytes(b"\xef\xbb\xbf" + bom_path.read_bytes())
    bad = corpus / "bad.md"
    bad.write_bytes(b"\xff\xfe\x00\x01not utf8")
    rc, out, err = run(capsys, "build", corpus, "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["added"] == 3
    assert "bad.md" in err
    db = corpus / ".fts_index.sqlite3"
    data = query_json(capsys, db, "bomtoken")
    assert data["hits"][0]["title"] == "带BOM标题"


@needs_fts5
def test_paths_with_spaces_chinese_and_hash(tmp_path, capsys):
    root = tmp_path / "我的 文档"
    write(root / "子 目录" / "中文 文件.md", "# 标题\nspacetoken\n")
    db = root / "索引 #1.sqlite3"
    rc, out, err = run(capsys, "build", root, "--db", db, "--json")
    assert rc == 0, err
    data = query_json(capsys, db, "spacetoken")
    assert data["hits"][0]["path"] == "子 目录/中文 文件.md"
    rc, out, err = run(capsys, "stats", "--db", db, "--json")
    assert rc == 0, err


@needs_fts5
def test_db_path_with_question_mark(tmp_path, capsys):
    if os.name == "nt":
        pytest.skip("Windows 文件名不允许 ?")
    root = tmp_path / "docs"
    write(root / "a.md", "# A\nqmarktoken\n")
    db = root / "idx?x#y.sqlite3"
    rc, _, err = run(capsys, "build", root, "--db", db, "--json")
    assert rc == 0, err
    data = query_json(capsys, db, "qmarktoken")
    assert len(data["hits"]) == 1


@needs_fts5
def test_large_file_over_5mb(tmp_path, capsys):
    root = tmp_path / "big"
    big = root / "big.md"
    root.mkdir()
    big.write_bytes(b"# Big\n" + b" " * (5 * 1024 * 1024 + 100) + b"bigtoken\n")
    rc, out, err = run(capsys, "build", root, "--json")
    assert rc == 0, err
    data = query_json(capsys, root / ".fts_index.sqlite3", "bigtoken")
    assert len(data["hits"]) == 1


# ---------------------------------------------------------------- error handling

def test_missing_dir_clean_error(tmp_path, capsys):
    rc, out, err = run(capsys, "build", tmp_path / "missing")
    assert rc != 0
    assert "目录不存在" in err
    assert "Traceback" not in err


@needs_fts5
def test_dir_is_file_clean_error(tmp_path, capsys):
    target = tmp_path / "file.md"
    write(target, "# x\n")
    rc, out, err = run(capsys, "build", target)
    assert rc != 0
    assert "不是目录" in err
    assert "Traceback" not in err


@needs_fts5
def test_db_points_to_directory(corpus, tmp_path, capsys):
    a_dir = tmp_path / "adir"
    a_dir.mkdir()
    rc, _, err = run(capsys, "build", corpus, "--db", a_dir)
    assert rc != 0 and "--db 指向目录" in err
    rc, _, err = run(capsys, "stats", "--db", a_dir)
    assert rc != 0 and "--db 指向目录" in err


def test_corrupt_db_clean_error(tmp_path, capsys):
    bad = tmp_path / "bad.sqlite3"
    bad.write_bytes(b"this is definitely not a sqlite database")
    rc, _, err = run(capsys, "query", "x", "--db", bad)
    assert rc != 0 and "Traceback" not in err
    assert "数据库" in err
    rc, _, err = run(capsys, "stats", "--db", bad)
    assert rc != 0 and "Traceback" not in err
    rc, _, err = run(capsys, "build", tmp_path, "--db", bad)
    assert rc != 0 and "Traceback" not in err


def test_missing_tables_clean_error(tmp_path, capsys):
    db = tmp_path / "other.sqlite3"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE unrelated(x TEXT)")
    conn.commit()
    conn.close()
    rc, _, err = run(capsys, "query", "x", "--db", db)
    assert rc != 0 and "缺少" in err
    rc, _, err = run(capsys, "stats", "--db", db)
    assert rc != 0 and "缺少" in err


def test_invalid_top_clean_error(corpus, capsys):
    rc, _, err = run(capsys, "query", "hello", "--db", corpus / "none.db",
                     "--top", "0")
    assert rc != 0
    assert "Traceback" not in err


def test_missing_required_dir_and_query_args(tmp_path, capsys):
    rc, _, err = run(capsys, "build")
    assert rc != 0 and "Traceback" not in err
    rc, _, err = run(capsys, "query", "--db", tmp_path / "x.db")
    assert rc != 0 and "Traceback" not in err


def test_query_stats_require_db(tmp_path, capsys):
    rc, _, err = run(capsys, "query", "hello")
    assert rc != 0 and "--db" in err
    rc, _, err = run(capsys, "stats")
    assert rc != 0 and "--db" in err


def test_script_runs_directly(corpus):
    if not HAS_FTS5:
        pytest.skip("当前 SQLite 不支持 FTS5")
    script = SCRIPTS / "fts_index.py"
    r = subprocess.run(
        [sys.executable, str(script), "build", str(corpus), "--json"],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["added"] == 2


def test_script_importable_as_module_name():
    spec = importlib.util.spec_from_file_location("fts_index_probe", SCRIPTS / "fts_index.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.tokenize("Hello 全文ABC检索") == ["hello", "全文", "abc", "检索"]
