# -*- coding: utf-8 -*-
"""readme_parity：中英文 README 标题树对齐、缺失 / 顺序检测、测试总数比对与 JSON 输出。"""
import json

from conftest import load_script

readme_parity = load_script("readme_parity")


def write(path, text):
    path.write_text(text, encoding="utf-8")
    return str(path)


def run(capsys, *argv):
    rc = readme_parity.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def make_pair(tmp_path, zh_text, en_text):
    zh = write(tmp_path / "README.md", zh_text)
    en = write(tmp_path / "README.en.md", en_text)
    return zh, en


ZH_BASE = "# 工具\n\n## 安装\n\n## 用法\n\n### 示例\n"
EN_BASE = "# Tool\n\n## Install\n\n## Usage\n\n### Examples\n"


def test_aligned_structure_has_no_issues(tmp_path, capsys):
    zh, en = make_pair(tmp_path, ZH_BASE, EN_BASE)
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--check")
    assert rc == 0
    assert "缺失的英文标题（0）" in out
    assert "缺失的中文标题（0）" in out
    assert "标题顺序一致：是" in out


def test_missing_english_heading_detected(tmp_path, capsys):
    zh, en = make_pair(tmp_path, ZH_BASE,
                       "# Tool\n\n## Install\n\n### Examples\n")
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--check")
    assert rc == 1
    assert "缺失的英文标题（1）" in out
    assert "用法" in out


def test_missing_chinese_heading_detected(tmp_path, capsys):
    zh, en = make_pair(tmp_path, "# 工具\n\n## 安装\n\n## 用法\n\n## 致谢\n",
                       EN_BASE)
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--check")
    assert rc == 1
    assert "缺失的中文标题（1）" in out
    assert "Examples" in out


def test_exact_title_match_wins_over_level_pairing(tmp_path, capsys):
    zh, en = make_pair(tmp_path,
                       "# Tool\n\n## Install\n\n## Usage\n\n## License\n",
                       "# Tool\n\n## Install\n\n## License\n")
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--check")
    assert rc == 1
    assert "缺失的英文标题（1）" in out
    assert "Usage" in out
    assert "缺失的中文标题（0）" in out


def test_translated_headings_pair_by_level(tmp_path, capsys):
    zh, en = make_pair(tmp_path, ZH_BASE, EN_BASE)
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--check")
    assert rc == 0
    assert "缺失的英文标题（0）" in out
    assert "缺失的中文标题（0）" in out


def test_heading_order_mismatch_detected(tmp_path, capsys):
    zh, en = make_pair(tmp_path,
                       "# Tool\n\n## Install\n\n## Usage\n",
                       "# Tool\n\n## Usage\n\n## Install\n")
    result = readme_parity.compare_texts(
        (tmp_path / "README.md").read_text(encoding="utf-8"),
        (tmp_path / "README.en.md").read_text(encoding="utf-8"),
    )
    assert result["order_ok"] is False
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--json")
    assert rc == 0
    assert json.loads(out)["order_ok"] is False


def test_test_count_mismatch_fails_check(tmp_path, capsys):
    zh, en = make_pair(
        tmp_path,
        "# 工具\n\n## 贡献\n\n共 266 个测试\n",
        "# Tool\n\n## Contributing\n\n266 tests\n",
    )
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--check")
    assert rc == 0
    assert "测试总数一致：是" in out

    write(tmp_path / "README.en.md", "# Tool\n\n## Contributing\n\n200 tests\n")
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--check")
    assert rc == 1
    assert "测试总数一致：否" in out
    rc2, _, _ = run(capsys, "--zh", zh, "--en", en)
    assert rc2 == 0


def test_missing_test_count_is_skipped(tmp_path, capsys):
    zh, en = make_pair(tmp_path,
                       "# 工具\n\n## 贡献\n\n无数字\n",
                       "# Tool\n\n## Contributing\n\nno count here\n")
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--check")
    assert rc == 0
    assert "测试总数一致：是" in out


def test_json_shape(tmp_path, capsys):
    zh, en = make_pair(tmp_path,
                       "# 工具\n\n## 安装\n\n## 用法\n",
                       "# Tool\n\n## Install\n")
    rc, out, _ = run(capsys, "--zh", zh, "--en", en, "--json")
    data = json.loads(out)
    assert set(data) == {"missing_en", "missing_zh", "order_ok"}
    assert isinstance(data["missing_en"], list)
    assert isinstance(data["missing_zh"], list)
    assert isinstance(data["order_ok"], bool)
    assert data["missing_en"] == ["用法"]
    assert data["missing_zh"] == []
    assert data["order_ok"] is True


def test_fenced_code_heading_ignored(tmp_path):
    zh, en = make_pair(
        tmp_path,
        "# 工具\n\n```bash\n## 不是标题\n```\n\n## 安装\n",
        "# Tool\n\n```bash\n## not a heading\n```\n\n## Install\n",
    )
    assert readme_parity.extract_headings((tmp_path / "README.md").read_text(encoding="utf-8")) == [
        (1, "工具"), (2, "安装")]


def test_missing_file_returns_error(tmp_path, capsys):
    rc, _, err = run(capsys, "--zh", tmp_path / "nope.md", "--en", tmp_path / "nope.en.md")
    assert rc == 1
    assert "错误" in err
