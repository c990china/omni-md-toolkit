"""版式自整理 / 质量门禁 / 表格修复 / 广告清理。"""
import json
import sys

from conftest import load_script


# ---------------------------------------------------------------- md_reorganizer

def test_full_reorganize_collapses_blank_lines_and_is_idempotent():
    mr = load_script("md_reorganizer")
    src = ("# 报告\n\n\n\n第一段正文，讲背景。\n\n\n\n## 结论\n\n\n正文结论。\n"
           "\n\n| 部门 | 数量 |\n| --- | --- |\n| 研发 | 7 |\n\n\n- 条目一\n- 条目二\n")
    once = mr.full_reorganize(src)
    assert "\n\n\n" not in once                           # 多余空行压成一个
    assert once.endswith("\n") and not once.endswith("\n\n")
    assert "第一段正文，讲背景。" in once and "| 研发 | 7 |" in once
    assert mr.full_reorganize(once) == once                # 幂等：全链路只跑一次


def test_normalize_blank_lines_puts_a_blank_line_before_headings():
    mr = load_script("md_reorganizer")
    assert mr.normalize_blank_lines("# 一\n正文一\n## 二\n正文二\n") == "# 一\n正文一\n\n## 二\n正文二\n"


def test_title_blacklist_is_read_from_environment(tmp_path, monkeypatch):
    bl = tmp_path / "bl.txt"
    bl.write_text("# 注释行不算\n现在是时候把大象提出来了\n\n", encoding="utf-8")
    monkeypatch.setenv("TITLE_BLACKLIST", str(bl))
    mr = load_script("md_reorganizer")                     # 新加载的模块才会在导入时读取环境变量
    assert mr._load_extra_title_blacklist() == {"现在是时候把大象提出来了"}
    assert "现在是时候把大象提出来了" in mr._EXTRA_TITLE_BLACKLIST


def test_shipped_title_blacklist_is_found_next_to_scripts():
    """仓库自带的 标题黑名单.txt 必须被找到（否则用户维护的例外清单静默失效）。"""
    mr = load_script("md_reorganizer")
    assert mr._EXTRA_TITLE_BLACKLIST, "未读到随包的 标题黑名单.txt"
    assert all("#" not in w for w in mr._EXTRA_TITLE_BLACKLIST)   # 注释行不入表


def test_numbered_heading_right_after_a_title_stays_a_separate_heading():
    """大标题后紧跟带编号的小标题是两个标题（Word / EPUB 里两行相邻），不能当断裂标题拼成一行。"""
    mr = load_script("md_reorganizer")
    src = "# 年度报告\n# 1. 概述\n概述正文。\n# 2. 展望\n展望正文。\n"
    out = mr.full_reorganize(src)
    assert out == "# 年度报告\n\n## 1. 概述\n概述正文。\n\n## 2. 展望\n展望正文。\n"
    assert mr.full_reorganize(out) == out                     # 幂等


def test_merge_broken_headings_still_joins_real_fragments():
    mr = load_script("md_reorganizer")
    assert mr.merge_broken_headings("# 一\n# 国内外发展\n# 情况\n正文。") == "# 一、国内外发展情况\n正文。"
    # 断片自己以编号开头：后面那行没有编号，仍是同一标题的断片
    assert mr.merge_broken_headings("# 1.1 国内外发展\n# 情况\n正文。") == "# 1.1 国内外发展情况\n正文。"


# ---------------------------------------------------------------- md_lint

def _lint_json(md_path, monkeypatch, capsys, *extra):
    ml = load_script("md_lint")
    monkeypatch.setattr(sys, "argv", ["md_lint", str(md_path), "--json", *extra])
    rc = ml.main()
    return rc, json.loads(capsys.readouterr().out)[0]


def _codes(report):
    return {f["code"] for f in report["findings"]}


def test_lint_passes_a_clean_document(tmp_path, monkeypatch, capsys):
    md = tmp_path / "ok.md"
    md.write_text("# 标题\n\n这是一段正文。\n", encoding="utf-8")
    rc, rep = _lint_json(md, monkeypatch, capsys)
    assert rc == 0 and rep["summary"]["E"] == 0
    assert rep["error"] is None


def test_lint_flags_two_h1_as_error(tmp_path, monkeypatch, capsys):
    md = tmp_path / "two.md"
    md.write_text("# 一\n\n正文。\n\n# 二\n\n正文。\n", encoding="utf-8")
    rc, rep = _lint_json(md, monkeypatch, capsys)
    assert rc == 1 and "E-STR-01" in _codes(rep)


def test_lint_flags_table_without_separator_row(tmp_path, monkeypatch, capsys):
    md = tmp_path / "tbl.md"
    md.write_text("# 标题\n\n| a | b |\n| 1 | 2 |\n", encoding="utf-8")
    rc, rep = _lint_json(md, monkeypatch, capsys)
    assert rc == 1 and "E-TBL-01" in _codes(rep)


def test_lint_only_warns_about_trailing_spaces(tmp_path, monkeypatch, capsys):
    md = tmp_path / "ws.md"
    md.write_text("# 标题\n\n正文。  \n", encoding="utf-8")
    rc, rep = _lint_json(md, monkeypatch, capsys)
    assert rc == 0 and "W-ENC-03" in _codes(rep)           # 默认门槛 error：W 不拦截
    rc2, _ = _lint_json(md, monkeypatch, capsys, "--fail-on", "warning")
    assert rc2 == 2                                        # 门槛调到 warning：仅 W 也判失败


def test_lint_never_modifies_the_file(tmp_path, monkeypatch, capsys):
    md = tmp_path / "keep.md"
    md.write_bytes(b"# \xe4\xb8\x80\n\n\xe6\xad\xa3\xe6\x96\x87\xe3\x80\x82   \n\r\n# \xe4\xba\x8c\n")
    before = md.read_bytes()
    _lint_json(md, monkeypatch, capsys)
    assert md.read_bytes() == before                       # 只读体检


def test_lint_reports_loss_against_source_docx(tmp_path, monkeypatch, capsys, sample_docx):
    """相对源文件丢字是 E 级：把译文删掉一段后必须被查出。"""
    from conftest import DOCX_PARAS

    md = tmp_path / "报告.md"
    md.write_text("# 报告\n\n" + DOCX_PARAS[0] + "\n", encoding="utf-8")      # 少了第二段和表格
    rc, rep = _lint_json(md, monkeypatch, capsys, "--source", str(sample_docx))
    assert rc == 1 and "E-LOSS-01" in _codes(rep)


def test_lint_loss_check_ignores_the_generated_book_title_for_untitled_ebooks(tmp_path, monkeypatch, capsys):
    """元数据里没有书名的电子书：H1 是按输出文件名**合成**的，不是源文件内容。

    比对基准是用临时名 "src" 抽的，成品标题则是输出文件名，两侧标题不同；书里凑不齐 s / r / c 时
    （纯中文书）会被报成缺 3 个字符，整本被拦下。
    """
    from conftest import EPUB_CH1, make_epub

    epub = make_epub(tmp_path / "书.epub", title=None)
    k = load_script("kindle_to_md")
    md = tmp_path / "之书.md"
    text = k.extract(str(epub), str(tmp_path / "assets"), "之书")
    assert text.startswith("# 之书\n")                    # 书名由文件名合成
    md.write_text(text, encoding="utf-8")
    rc, rep = _lint_json(md, monkeypatch, capsys, "--source", str(epub))
    assert "E-LOSS-01" not in _codes(rep)                 # 一字未删：不报丢字

    md.write_text(text.replace(EPUB_CH1[2], ""), encoding="utf-8")   # 删掉一章正文
    rc, rep = _lint_json(md, monkeypatch, capsys, "--source", str(epub))
    assert rc == 1 and "E-LOSS-01" in _codes(rep)         # 真丢字仍然拦下


def test_rule_table_matches_readme():
    ml = load_script("md_lint")
    levels = [lvl for lvl, _ in ml.RULES.values()]
    assert len(ml.RULES) == 34
    assert (levels.count("E"), levels.count("W"), levels.count("I")) == (7, 23, 4)


# ---------------------------------------------------------------- fix_tables

BROKEN_TABLE = (
    "| 姓名 | 代立信 | 代立信 |\n"
    "| 职务 | 项目经理 | 项目经理 |\n"
    "| 职务 | 项目经理 | 项目经理 |\n"
)


def test_fix_tables_repairs_table_polluted_by_merged_cells():
    ft = load_script("fix_tables")
    log = []
    fixed = ft.process_text(BROKEN_TABLE, log)
    assert fixed == "| 姓名 | 代立信 |\n| --- | --- |\n| 职务 | 项目经理 |\n"
    assert any("删重复行" in line for line in log)


def test_fix_tables_previews_by_default(tmp_path):
    ft = load_script("fix_tables")
    md = tmp_path / "x.md"
    md.write_text(BROKEN_TABLE, encoding="utf-8")
    changed, _ = ft.fix_file(str(md))                     # 默认 apply=False
    assert changed and md.read_text(encoding="utf-8") == BROKEN_TABLE     # 只预览，不写盘
    ft.fix_file(str(md), apply=True)
    assert "| --- |" in md.read_text(encoding="utf-8")


def test_fix_tables_leaves_code_fences_alone():
    ft = load_script("fix_tables")
    text = "```md\n| a | a | a |\n```\n"
    assert ft.process_text(text, []) == text


# ---------------------------------------------------------------- ad_clean

def test_clean_text_removes_ad_lines_but_keeps_images():
    ac = load_script("ad_clean")
    md = ("# 标题\n\n正文一段。\n\n扫码关注公众号获取更多资料。\n"
          "![二维码](assets_x/qr.png)\n\n结尾。\n")
    out, n = ac.clean_text(md)
    assert n == 1
    assert "扫码关注" not in out
    assert "正文一段。" in out and "结尾。" in out
    assert "![二维码](assets_x/qr.png)" in out             # 图片行交给视觉模型判断，这里不动
