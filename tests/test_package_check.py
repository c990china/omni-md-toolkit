"""package_check：打包前自检的通过/失败路径、JSON 结构与退出码。"""
import json
import subprocess

from conftest import REPO_ROOT, load_script

PYPROJECT = """[build-system]
requires = ["hatchling>=1.26"]
build-backend = "hatchling.build"

[project]
name = "omni-md-toolkit"
version = "1.4.0"
description = "demo"
readme = "README.md"
license = "MIT"
requires-python = ">=3.10,<3.15"
"""

INIT = '__version__ = "1.4.0"\n'


def _git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")


def make_repo(tmp_path, pyproject=PYPROJECT, init=INIT, readmes=("README.md", "README.en.md")):
    root = tmp_path / "repo"
    (root / "src" / "omni_md_toolkit").mkdir(parents=True)
    (root / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    (root / "src" / "omni_md_toolkit" / "__init__.py").write_text(init, encoding="utf-8")
    for name in readmes:
        (root / name).write_text("# demo\n", encoding="utf-8")
    _git(root, "init")
    _git(root, "add", "pyproject.toml", "src", *readmes)
    return root


def _by_name(checks):
    return {c["name"]: c for c in checks}


def test_valid_repo_passes_and_exits_zero(tmp_path, capsys):
    root = make_repo(tmp_path)
    mod = load_script("package_check")
    rc = mod.main(["--root", str(root)])
    out, err = capsys.readouterr()
    assert rc == 0
    assert "PASS" in out and "结论: 打包前自检通过" in out
    assert err == ""


def test_missing_metadata_fields_fail(tmp_path):
    pyproject = PYPROJECT.replace('description = "demo"\n', "").replace('license = "MIT"\n', "")
    root = make_repo(tmp_path, pyproject=pyproject)
    mod = load_script("package_check")
    checks = _by_name(mod.run_checks(str(root)))
    assert checks["pyproject_metadata"]["status"] == "FAIL"
    assert "description" in checks["pyproject_metadata"]["detail"]
    assert "license" in checks["pyproject_metadata"]["detail"]
    assert checks["version_sync"]["status"] == "PASS"


def test_missing_pyproject_fails(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init")
    mod = load_script("package_check")
    checks = _by_name(mod.run_checks(str(root)))
    assert checks["pyproject_metadata"]["status"] == "FAIL"
    assert checks["version_sync"]["status"] == "FAIL"


def test_missing_readme_fails(tmp_path):
    root = make_repo(tmp_path, readmes=("README.md",))
    mod = load_script("package_check")
    checks = _by_name(mod.run_checks(str(root)))
    assert checks["readme_files"]["status"] == "FAIL"
    assert "README.en.md" in checks["readme_files"]["detail"]


def test_version_mismatch_fails(tmp_path):
    root = make_repo(tmp_path, init='__version__ = "1.3.9"\n')
    mod = load_script("package_check")
    checks = _by_name(mod.run_checks(str(root)))
    assert checks["version_sync"]["status"] == "FAIL"
    assert "1.4.0" in checks["version_sync"]["detail"]
    assert "1.3.9" in checks["version_sync"]["detail"]


def test_missing_init_version_fails(tmp_path):
    root = make_repo(tmp_path, init='"""no version"""\n')
    mod = load_script("package_check")
    checks = _by_name(mod.run_checks(str(root)))
    assert checks["version_sync"]["status"] == "FAIL"


def test_large_tracked_file_fails_but_untracked_ignored(tmp_path, capsys):
    root = make_repo(tmp_path)
    mod = load_script("package_check")
    limit_mb = 0.001
    big = root / "blob.bin"
    big.write_bytes(b"0" * (1024 * 1024))  # 1MB
    untracked = root / "untracked.bin"
    untracked.write_bytes(b"0" * (1024 * 1024))
    _git(root, "add", "blob.bin")

    rc = mod.main(["--root", str(root), "--max-mb", str(limit_mb), "--json"])
    out, err = capsys.readouterr()
    payload = json.loads(out)
    assert rc == 1
    assert payload["ok"] is False
    checks = _by_name(payload["checks"])
    assert checks["large_files"]["status"] == "FAIL"
    assert "blob.bin" in checks["large_files"]["detail"]
    assert "untracked.bin" not in checks["large_files"]["detail"]
    assert err == ""


def test_large_file_threshold_boundary(tmp_path):
    root = make_repo(tmp_path)
    mod = load_script("package_check")
    f = root / "exact.bin"
    f.write_bytes(b"x" * 1024)  # 1KB
    _git(root, "add", "exact.bin")
    # 1KB <= 1KB 阈值（0.0009765625MB），应通过；严格大于才失败
    exact_mb = 1024 / (1024 * 1024)
    assert _by_name(mod.run_checks(str(root), exact_mb))["large_files"]["status"] == "PASS"
    assert _by_name(mod.run_checks(str(root), 0.0001))["large_files"]["status"] == "FAIL"


def test_non_git_root_large_files_fails(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    mod = load_script("package_check")
    checks = _by_name(mod.run_checks(str(root)))
    assert checks["large_files"]["status"] == "FAIL"


def test_json_structure_and_exit_code_on_failure(tmp_path, capsys):
    root = make_repo(tmp_path, readmes=("README.md",))
    mod = load_script("package_check")
    rc = mod.main(["--root", str(root), "--json"])
    out, err = capsys.readouterr()
    payload = json.loads(out)
    assert rc == 1
    assert set(payload) >= {"ok", "root", "max_mb", "summary", "checks"}
    assert set(payload["summary"]) >= {"pass", "fail"}
    assert payload["summary"]["pass"] + payload["summary"]["fail"] == len(payload["checks"])
    assert payload["ok"] == (payload["summary"]["fail"] == 0)
    for c in payload["checks"]:
        assert c["status"] in {"PASS", "FAIL"}
        assert c["name"] and "detail" in c and "fix" in c
    assert err == ""


def test_fallback_parser_handles_project_scalars():
    mod = load_script("package_check")
    text = (
        "[build-system]\nrequires = []\n"
        "[project]\n"
        'name = "omni-md-toolkit"  # comment\n'
        'version = "1.4.0"\n'
        'description = "a # b"\n'
        'readme = "README.md"\n'
        'license = "MIT"\n'
        'requires-python = ">=3.10,<3.15"\n'
        'authors = [{ name = "x" }]\n'
        "[project.urls]\nHomepage = 'https://example.com'\n"
    )
    project = mod.parse_project_table(text)
    assert project["name"] == "omni-md-toolkit"
    assert project["version"] == "1.4.0"
    assert project["description"] == "a # b"
    assert project["requires-python"] == ">=3.10,<3.15"
    assert "Homepage" not in project


def test_real_repository_passes(capsys):
    mod = load_script("package_check")
    rc = mod.main(["--root", str(REPO_ROOT), "--json"])
    out, _ = capsys.readouterr()
    payload = json.loads(out)
    assert rc == 0, payload
    assert payload["ok"] is True


def test_registered_in_cli():
    from omni_md_toolkit import cli

    assert "package_check" in cli.COMMANDS
