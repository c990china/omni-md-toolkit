"""pre-commit 钩子、可复用 GitHub Action 与 md_lint 多文件调用。"""
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_md_lint(*args):
    r = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "md_lint.py"), *map(str, args)],
                       capture_output=True, check=False)
    r.out = r.stdout.decode("utf-8", "replace")
    r.err = r.stderr.decode("utf-8", "replace")
    return r


def make_md(path, text):
    path.write_text(text, encoding="utf-8")
    return path


GOOD_MD = "# 标题\n\n正文内容。\n"


def _hook_blocks(text):
    blocks = {}
    current = None
    for line in text.splitlines():
        if line.startswith("- id:"):
            current = line.split(":", 1)[1].strip()
            blocks[current] = []
        elif current is not None:
            blocks[current].append(line)
    return blocks


def test_pre_commit_hooks_yaml_declares_both_hooks():
    text = (REPO_ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    blocks = _hook_blocks(text)
    assert "omni-md-lint" in blocks and "omni-md-fix-tables" in blocks

    lint = "\n".join(blocks["omni-md-lint"])
    assert "md_lint" in lint
    assert "files: \\.md$" in lint or "files: \\.md$" in lint.replace("\\\\", "\\")
    assert "pass_filenames: true" in lint

    fix = "\n".join(blocks["omni-md-fix-tables"])
    assert "fix_tables" in fix and "--apply" in fix
    assert "--write" not in fix


def test_reusable_workflow_uses_workflow_call_and_fail_on_warning():
    wf = (REPO_ROOT / ".github" / "workflows" / "md-lint-reusable.yml").read_text(encoding="utf-8")
    assert "workflow_call:" in wf
    assert "paths:" in wf and "strict:" in wf
    assert "--fail-on warning" in wf
    assert "--strict" not in wf
    assert "md_lint" in wf


def test_md_lint_accepts_multiple_file_paths(tmp_path):
    a = make_md(tmp_path / "a.md", GOOD_MD)
    b = make_md(tmp_path / "b.md", GOOD_MD)
    r = run_md_lint(a, b, "--json")
    assert r.returncode == 0
    data = json.loads(r.out)
    assert {item["file"] for item in data} == {str(a), str(b)}


def test_md_lint_multiple_files_aggregates_failure_exit_code(tmp_path):
    good = make_md(tmp_path / "good.md", GOOD_MD)
    bad = make_md(tmp_path / "bad.md", "正文没有标题。\n")     # E-STR-01：缺 H1
    r = run_md_lint(good, bad)
    assert r.returncode == 1
    assert str(bad) in r.out


def test_md_lint_multi_file_duplicates_are_deduped(tmp_path):
    a = make_md(tmp_path / "a.md", GOOD_MD)
    r = run_md_lint(a, a, "--json")
    assert r.returncode == 0
    assert len(json.loads(r.out)) == 1


def test_md_lint_single_file_and_directory_modes_unchanged(tmp_path):
    a = make_md(tmp_path / "a.md", GOOD_MD)
    sub = tmp_path / "sub"
    sub.mkdir()
    make_md(sub / "hidden.md", GOOD_MD)

    r = run_md_lint(a, "--json")
    assert r.returncode == 0 and len(json.loads(r.out)) == 1

    r = run_md_lint(tmp_path, "--json")
    assert r.returncode == 0 and len(json.loads(r.out)) == 1       # 非递归：只扫目录顶层

    r = run_md_lint(tmp_path, "-r", "--json")
    assert r.returncode == 0 and len(json.loads(r.out)) == 2       # 递归包含子目录

    r = run_md_lint(tmp_path / "missing.md")
    assert r.returncode == 3 and "未找到任何 .md" in r.err

    r = run_md_lint()
    assert r.returncode == 2


def test_fix_tables_accepts_multiple_paths(tmp_path):
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    broken = "| A | B |\n| 1 | 1 |\n"
    a.write_text(broken, encoding="utf-8")
    b.write_text(broken, encoding="utf-8")
    r = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "fix_tables.py"),
                        str(a), str(b), "--apply"], capture_output=True, check=False)
    assert r.returncode == 0
    assert a.read_text(encoding="utf-8") != broken
    assert b.read_text(encoding="utf-8") != broken
