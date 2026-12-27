"""语料统计脚本 corpus_stats：规模、结构、质量、语言占比与导出。"""
import csv
import json
from pathlib import Path

from conftest import load_script

ZH_MD = (
    "# 中文标题\n\n"
    "## 小节一\n\n"
    "这是中文正文，混排 English words。\n\n"
    "### 小节二\n\n"
    "| 列A | 列B |\n"
    "| --- | --- |\n"
    "| 1 | 2 |\n\n"
    "```python\n"
    "# 代码里的井号不算标题\n"
    'print("![x](y.png)")\n'
    "[链接示例](https://ignored.example)\n"
    "```\n\n"
    "![示意图](img.png)\n\n"
    "[参考链接](https://example.com)\n"
)

EN_MD = (
    "# English Title\n\n"
    "## Section One\n\n"
    "English paragraph with several words.\n\n"
    "```bash\n"
    "echo hello\n"
    "```\n\n"
    "![diagram](diagram.png)\n\n"
    "[reference](https://example.org)\n"
)

ORPHAN_MD = "# Only Heading\n\n## Sub Heading\n"
NESTED_MD = "# Nested\n\nBody text.\n"
NOTES_TXT = "# Ignore me\n"


def write_bytes(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def make_corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    write_bytes(corpus / "zh.md", ZH_MD)
    write_bytes(corpus / "en.md", EN_MD)
    write_bytes(corpus / "empty.md", "")
    write_bytes(corpus / "orphan.md", ORPHAN_MD)
    write_bytes(corpus / "sub" / "nested.md", NESTED_MD)
    write_bytes(corpus / "notes.txt", NOTES_TXT)
    return corpus


def run_json(capsys, mod, *args):
    rc = mod.main(list(args))
    out = capsys.readouterr().out
    assert rc == 0
    return json.loads(out)


def test_recursive_directory_stats(tmp_path, capsys):
    mod = load_script("corpus_stats")
    corpus = make_corpus(tmp_path)
    data = run_json(capsys, mod, "--dir", str(corpus), "--recursive", "--json")

    assert data["file_count"] == 5
    assert data["total_chars"] == sum(
        len(s) for s in (ZH_MD, EN_MD, "", ORPHAN_MD, NESTED_MD))
    assert data["total_lines"] == sum(
        len(s.splitlines()) for s in (ZH_MD, EN_MD, "", ORPHAN_MD, NESTED_MD))
    assert data["max_file_chars"] == max(
        len(s) for s in (ZH_MD, EN_MD, "", ORPHAN_MD, NESTED_MD))
    assert data["avg_chars"] == round(data["total_chars"] / 5, 2)

    assert data["headings"]["h1"] == 4
    assert data["headings"]["h2"] == 3
    assert data["headings"]["h3"] == 1
    assert data["code_fences"] == 2
    assert data["tables"] == 1
    assert data["images"] == 2
    assert data["links"] == 2
    assert data["empty_files"] == 1
    assert data["unfinished_files"] == 1
    assert data["orphan_heading_files"] == 1
    assert data["missing_trailing_newline_files"] == 0

    by_name = {Path(r["path"]).name: r for r in data["files"]}
    assert by_name["zh.md"]["h1"] == 1
    assert by_name["zh.md"]["h2"] == 1
    assert by_name["zh.md"]["h3"] == 1
    assert by_name["zh.md"]["code_fences"] == 1
    assert by_name["zh.md"]["tables"] == 1
    assert by_name["zh.md"]["images"] == 1
    assert by_name["zh.md"]["links"] == 1
    assert by_name["en.md"]["tables"] == 0
    assert by_name["empty.md"]["chars"] == 0
    assert by_name["empty.md"]["empty"] is True
    assert by_name["orphan.md"]["orphan_heading"] is True
    assert by_name["orphan.md"]["unfinished"] is True

    lang = data["language"]
    assert lang["cjk_chars"] > 0 and lang["latin_chars"] > 0
    assert 0 < lang["cjk_ratio"] < 1
    assert lang["cjk_ratio"] + lang["latin_ratio"] == 1


def test_non_recursive_and_non_md_ignored(tmp_path, capsys):
    mod = load_script("corpus_stats")
    corpus = make_corpus(tmp_path)
    data = run_json(capsys, mod, "--dir", str(corpus), "--json")
    assert data["file_count"] == 4
    assert data["headings"]["h1"] == 3
    assert data["headings"]["h2"] == 3
    names = {Path(r["path"]).name for r in data["files"]}
    assert "nested.md" not in names
    assert "notes.txt" not in names

    all_data = run_json(
        capsys, mod, "--dir", str(corpus), "--all", "--json")
    assert all_data["file_count"] == 5
    assert "notes.txt" in {Path(r["path"]).name for r in all_data["files"]}


def test_file_list_input_and_oversize_threshold(tmp_path, capsys):
    mod = load_script("corpus_stats")
    corpus = make_corpus(tmp_path)
    data = run_json(
        capsys, mod,
        str(corpus / "zh.md"), str(corpus / "en.md"), str(corpus / "empty.md"),
        "--max-chars", "10", "--json")
    assert data["file_count"] == 3
    assert data["oversize_files"] == 2
    assert data["empty_files"] == 1


def test_missing_trailing_newline_vs_orphan_heading(tmp_path, capsys):
    mod = load_script("corpus_stats")
    d = tmp_path / "d"
    write_bytes(d / "no_newline.md", "# Title\n\nBody")
    write_bytes(d / "orphan.md", "# Title\n\n## Sub\n")
    write_bytes(d / "ok.md", "# Title\n\nBody\n")
    data = run_json(capsys, mod, "--dir", str(d), "--json")
    by_name = {Path(r["path"]).name: r for r in data["files"]}
    assert by_name["no_newline.md"]["missing_trailing_newline"] is True
    assert by_name["no_newline.md"]["orphan_heading"] is False
    assert by_name["no_newline.md"]["unfinished"] is True
    assert by_name["orphan.md"]["orphan_heading"] is True
    assert by_name["orphan.md"]["missing_trailing_newline"] is False
    assert by_name["orphan.md"]["unfinished"] is True
    assert by_name["ok.md"]["unfinished"] is False
    assert data["unfinished_files"] == 2


def test_empty_directory_does_not_crash(tmp_path, capsys):
    mod = load_script("corpus_stats")
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    data = run_json(capsys, mod, "--dir", str(empty_dir), "--json")
    assert data["file_count"] == 0
    assert data["total_chars"] == 0
    assert data["total_lines"] == 0
    assert data["avg_chars"] == 0
    assert data["median_chars"] == 0
    assert data["max_file_chars"] == 0
    assert data["empty_files"] == 0
    assert data["files"] == []
    assert all(v == 0 for v in data["headings"].values())
    assert data["language"]["guessed"] == "unknown"

    rc = mod.main(["--dir", str(empty_dir)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "文件数" in out and "0" in out


def test_human_output_and_lang_flag(tmp_path, capsys):
    mod = load_script("corpus_stats")
    corpus = make_corpus(tmp_path)
    rc = mod.main(["--dir", str(corpus), "--recursive"])
    plain = capsys.readouterr().out
    assert rc == 0
    assert "文件数" in plain and "代码围栏" in plain
    assert "中文占比" not in plain

    rc = mod.main(["--dir", str(corpus), "--recursive", "--lang"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "中文占比" in out and "英文占比" in out


def test_csv_export(tmp_path, capsys):
    mod = load_script("corpus_stats")
    corpus = make_corpus(tmp_path)
    csv_path = tmp_path / "stats.csv"
    rc = mod.main(["--dir", str(corpus), "--csv", str(csv_path)])
    assert rc == 0
    capsys.readouterr()
    with csv_path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 4
    assert "path" in rows[0] and "code_fences" in rows[0]
    zh_row = next(r for r in rows if r["path"].endswith("zh.md"))
    assert zh_row["h1"] == "1" and zh_row["tables"] == "1"
    assert zh_row["images"] == "1" and zh_row["links"] == "1"


def test_chunk_preview_runs_or_degrades_gracefully(tmp_path, capsys):
    mod = load_script("corpus_stats")
    corpus = make_corpus(tmp_path)
    data = run_json(
        capsys, mod, "--dir", str(corpus), "--recursive",
        "--chunk-preview", "--chunk-max-chars", "40",
        "--chunk-sample", "2", "--json")
    cp = data["chunk_preview"]
    assert isinstance(cp["available"], bool)
    if cp["available"]:
        assert cp["sampled_files"] == 2
        assert cp["total_chunks"] >= 1
        assert cp["oversize_chunks"] >= 0
        assert cp["avg_chunk_chars"] >= 0
        assert cp["avg_chunk_tokens"] >= 0
        assert cp["max_chunk_chars"] >= 1


def test_missing_path_exits_2(tmp_path, capsys):
    mod = load_script("corpus_stats")
    rc = mod.main(["--dir", str(tmp_path / "nope")])
    err = capsys.readouterr().err
    assert rc == 2
    assert "路径不存在" in err
