"""release_notes：CHANGELOG 版本段抽取与版本一致性校验。"""
import json
from pathlib import Path

import pytest

from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parents[1]
mod = load_script("release_notes")

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- Unreleased feature.

## [1.4.0] - 2026-12-23

### Added

- Added PyPI packaging.
- Added CI workflow.

### Fixed

- Fixed Windows path handling.
  with a continuation line.

## [1.3.0] - 2026-10-12

### Added

- First public release.

### Changed

- Adopted MIT license.

### Removed

- Removed legacy flag.
"""


def make_changelog(tmp_path, text=CHANGELOG):
    p = tmp_path / "CHANGELOG.md"
    p.write_text(text, encoding="utf-8")
    return p


def make_check_files(tmp_path, pyproject_version="1.4.0", init_version="1.4.0",
                     changelog_text=CHANGELOG):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[project]\nname = "demo"\nversion = "%s"\n' % pyproject_version, encoding="utf-8")
    init = tmp_path / "__init__.py"
    init.write_text('__version__ = "%s"\n' % init_version, encoding="utf-8")
    changelog = make_changelog(tmp_path, changelog_text)
    return changelog, pyproject, init


def run_main(monkeypatch, argv, capsys):
    code = mod.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# ---------------------------------------------------------------- 抽取

def test_default_outputs_latest_released_section(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    monkeypatch.chdir(tmp_path)
    code, out, err = run_main(monkeypatch, ["--changelog", str(changelog)], capsys)
    assert code == 0 and not err
    assert out.startswith("## [1.4.0] - 2026-12-23")
    assert "Added PyPI packaging." in out
    assert "Unreleased feature." not in out
    assert "[1.3.0]" not in out


def test_version_selects_specific_section(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "--version", "1.3.0"], capsys)
    assert code == 0 and not err
    assert out.startswith("## [1.3.0] - 2026-10-12")
    assert "Adopted MIT license." in out


def test_unreleased_section(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "--unreleased"], capsys)
    assert code == 0 and not err
    assert out.startswith("## [Unreleased]")
    assert "Unreleased feature." in out


def test_json_structure(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "--version", "1.3.0", "--json"], capsys)
    assert code == 0 and not err
    data = json.loads(out)
    assert data["version"] == "1.3.0"
    assert data["date"] == "2026-10-12"
    assert set(data["sections"]) == {"added", "changed", "fixed", "removed"}
    assert data["sections"]["added"] == ["First public release."]
    assert data["sections"]["changed"] == ["Adopted MIT license."]
    assert data["sections"]["removed"] == ["Removed legacy flag."]
    assert data["sections"]["fixed"] == []


def test_json_continuation_line_joined(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "--version", "1.4.0", "--json"], capsys)
    assert code == 0 and not err
    data = json.loads(out)
    assert data["sections"]["fixed"] == [
        "Fixed Windows path handling. with a continuation line."]


def test_json_unreleased_has_null_date(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "--unreleased", "--json"], capsys)
    assert code == 0 and not err
    data = json.loads(out)
    assert data["version"] == "Unreleased"
    assert data["date"] is None
    assert data["sections"]["added"] == ["Unreleased feature."]


def test_output_to_file(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    out_file = tmp_path / "notes.md"
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "-o", str(out_file)], capsys)
    assert code == 0 and not err and out == ""
    text = out_file.read_text(encoding="utf-8")
    assert text.startswith("## [1.4.0] - 2026-12-23")


def test_output_to_missing_directory_errors(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    code, out, err = run_main(
        monkeypatch,
        ["--changelog", str(changelog), "-o", str(tmp_path / "no_dir" / "notes.md")],
        capsys)
    assert code == 1 and "输出目录不存在" in err


# ---------------------------------------------------------------- 边界错误

def test_missing_changelog_errors(tmp_path, monkeypatch, capsys):
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(tmp_path / "nope.md")], capsys)
    assert code == 1
    assert "CHANGELOG 文件不存在" in err
    assert "Traceback" not in err


def test_unknown_version_errors(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "--version", "9.9.9"], capsys)
    assert code == 1
    assert "不存在版本 9.9.9" in err
    assert "1.4.0" in err


def test_empty_section_errors(tmp_path, monkeypatch, capsys):
    text = "# Changelog\n\n## [2.0.0] - 2026-01-01\n\n## [1.4.0] - 2026-12-23\n\n### Added\n\n- ok\n"
    changelog = make_changelog(tmp_path, text)
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "--version", "2.0.0"], capsys)
    assert code == 1
    assert "为空" in err


def test_empty_section_json_errors(tmp_path, monkeypatch, capsys):
    text = "# Changelog\n\n## [2.0.0] - 2026-01-01\n"
    changelog = make_changelog(tmp_path, text)
    code, out, err = run_main(
        monkeypatch, ["--changelog", str(changelog), "--version", "2.0.0", "--json"], capsys)
    assert code == 1
    assert "为空" in err


@pytest.mark.parametrize("heading", [
    "## 1.0.0 - 2026-01-01",
    "## [v1.0.0] - 2026-01-01",
    "## [1.0.0] 2026-01-01",
    "## [1.0.0] - not-a-date",
    "## [1.0.0]",
])
def test_nonstandard_heading_errors(tmp_path, monkeypatch, capsys, heading):
    text = "# Changelog\n\n%s\n\n### Added\n\n- item\n" % heading
    changelog = make_changelog(tmp_path, text)
    code, out, err = run_main(monkeypatch, ["--changelog", str(changelog)], capsys)
    assert code == 1
    assert "不规范" in err or "缺少日期" in err


def test_multiple_errors_plain_messages(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path, "# Changelog\n\nno sections here\n")
    code, out, err = run_main(monkeypatch, ["--changelog", str(changelog)], capsys)
    assert code == 1
    assert "没有已发布版本段" in err


def test_conflicting_flags_error(tmp_path, monkeypatch, capsys):
    changelog = make_changelog(tmp_path)
    code, out, err = run_main(
        monkeypatch,
        ["--changelog", str(changelog), "--unreleased", "--version", "1.4.0"],
        capsys)
    assert code == 1 and "不能同时使用" in err


# ---------------------------------------------------------------- --check

def test_check_consistent(tmp_path, monkeypatch, capsys):
    changelog, pyproject, init = make_check_files(tmp_path)
    code, out, err = run_main(
        monkeypatch,
        ["--check", "--changelog", str(changelog), "--pyproject", str(pyproject),
         "--init", str(init)],
        capsys)
    assert code == 0 and not err
    assert "版本一致" in out and "1.4.0" in out


def test_check_skips_unreleased_and_uses_latest_released(tmp_path, monkeypatch, capsys):
    changelog, pyproject, init = make_check_files(tmp_path)
    code, out, err = run_main(
        monkeypatch,
        ["--check", "--changelog", str(changelog), "--pyproject", str(pyproject),
         "--init", str(init)],
        capsys)
    assert code == 0
    assert "Unreleased" not in out


def test_check_mismatch_exits_1(tmp_path, monkeypatch, capsys):
    changelog, pyproject, init = make_check_files(tmp_path, init_version="1.3.9")
    code, out, err = run_main(
        monkeypatch,
        ["--check", "--changelog", str(changelog), "--pyproject", str(pyproject),
         "--init", str(init)],
        capsys)
    assert code == 1
    assert "版本不一致" in out
    assert "1.3.9" in out and "1.4.0" in out


def test_check_mismatch_json(tmp_path, monkeypatch, capsys):
    changelog, pyproject, init = make_check_files(
        tmp_path, pyproject_version="1.5.0", init_version="1.4.0")
    code, out, err = run_main(
        monkeypatch,
        ["--check", "--json", "--changelog", str(changelog), "--pyproject", str(pyproject),
         "--init", str(init)],
        capsys)
    assert code == 1
    data = json.loads(out)
    assert data["consistent"] is False
    assert data["versions"] == {"pyproject": "1.5.0", "init": "1.4.0", "changelog": "1.4.0"}
    assert {d["source"] for d in data["differences"]} == {"init", "changelog"}


def test_check_missing_file_errors(tmp_path, monkeypatch, capsys):
    changelog, pyproject, init = make_check_files(tmp_path)
    code, out, err = run_main(
        monkeypatch,
        ["--check", "--changelog", str(tmp_path / "missing.md"),
         "--pyproject", str(pyproject), "--init", str(init)],
        capsys)
    assert code == 1
    assert "CHANGELOG 文件不存在" in err


def test_check_no_released_section_errors(tmp_path, monkeypatch, capsys):
    text = "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- work in progress\n"
    changelog, pyproject, init = make_check_files(tmp_path, changelog_text=text)
    code, out, err = run_main(
        monkeypatch,
        ["--check", "--changelog", str(changelog), "--pyproject", str(pyproject),
         "--init", str(init)],
        capsys)
    assert code == 1
    assert "缺少已发布版本段" in out


def test_check_no_released_section_json_structured(tmp_path, monkeypatch, capsys):
    text = "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- work in progress\n"
    changelog, pyproject, init = make_check_files(tmp_path, changelog_text=text)
    code, out, err = run_main(
        monkeypatch,
        ["--check", "--json", "--changelog", str(changelog),
         "--pyproject", str(pyproject), "--init", str(init)],
        capsys)
    assert code == 1
    data = json.loads(out)
    assert data["consistent"] is False
    assert data["versions"]["changelog"] is None
    assert data["differences"][0]["source"] == "changelog"


def test_check_rejects_other_flags(tmp_path, monkeypatch, capsys):
    changelog, pyproject, init = make_check_files(tmp_path)
    code, out, err = run_main(
        monkeypatch,
        ["--check", "--version", "1.4.0", "--changelog", str(changelog),
         "--pyproject", str(pyproject), "--init", str(init)],
        capsys)
    assert code == 1
    assert "--check 不能与" in err


def test_check_real_repository_versions_consistent(capsys):
    code = mod.main(["--check"])
    out = capsys.readouterr().out
    assert code == 0, out


def test_section_to_json_has_all_keys(tmp_path):
    sections = mod.parse_changelog(CHANGELOG)
    sec = mod.pick_section(sections, version="1.4.0")
    data = mod.section_to_json(sec)
    assert list(data["sections"]) == ["added", "changed", "fixed", "removed"]
