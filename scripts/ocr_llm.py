# -*- coding: utf-8 -*-
"""扫描版 / 图片型 PDF 与图片 → Markdown：渲染页面 + 交给「当前模型」看图识别。

设计要点：
  - **不做 OCR，也不走任何网关 / 密钥**：本脚本只负责把页面渲染成图片并逐页落盘，
    然后把图片交给**正在使用本技能的模型**（当前模型）自己看图转 Markdown。
  - 逐页稿写到 `_pages/<源文件基名>/page_NN_ocr.md`；已存在的逐页稿自动跳过
    ⇒ 天然支持**断点续跑**。全部就绪后重跑本命令（或加 `--merge`）即自动合并。
  - 合并后的整篇 MD **会自动过一遍版式自整理**（md_reorganizer），并按「与源文件同名」
    的规则写成 `<源文件基名>.md`（**不再产出 `_整理.md` 之类的副本**）。
  - 若当前模型没有视觉能力，脚本会打印作业单提醒：请在客户端换用具备视觉能力的模型后重跑。
  - 批量模式（`--dir`）：递归扫描目录下的 PDF / 图片，逐文件断点续跑、汇总作业单、
    逐页稿齐全的文件自动合并；`--dry-run` 只预览，`--json` 输出机器可读摘要。
依赖：PyMuPDF（渲染 PDF）。**不需要 requests**。
"""
import os
import sys
import json
import argparse
import importlib.util

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))

SUPPORTED_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".webp")


def _find_script(name):
    for f in os.listdir(HERE):
        if f.endswith(name + ".py") or f.endswith("_" + name + ".py"):
            return os.path.join(HERE, f)
    return os.path.join(HERE, name + ".py")


def _load(name):
    target = _find_script(name)
    spec = importlib.util.spec_from_file_location(name, target)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ================= 渲染 + 交给当前模型（零网关、零密钥）=================

PAGES_DIRNAME = "_pages"
MANIFEST_NAME = "manifest.json"


def pages_dir_for(src_path, pages_dir=None):
    """逐页工作目录：默认 `<源文件同目录>/_pages/<源文件基名>/`。

    ★ 按源文件基名再分一层，避免**同一目录下的多个源文件共用页稿目录**而互相覆盖
      （例如 a.pdf 与 a.png 都用 page_01_ocr.md 就会串）。
    """
    if pages_dir:
        return pages_dir
    stem = os.path.splitext(os.path.basename(src_path))[0]
    return os.path.join(os.path.dirname(os.path.abspath(src_path)), PAGES_DIRNAME, stem)


def page_png_path(pages_dir, idx, ext=".png"):
    """第 idx 页的页面图片路径。

    ★ 单图输入时保留**源文件真实扩展名**（.jpg/.webp 不能硬叫 .png），
      否则文件名与内容不符，会误导看图的一方按错误格式解读。
    """
    return os.path.join(pages_dir, "page_%02d%s" % (idx, ext))


def page_draft_path(pages_dir, idx):
    """逐页稿路径：把第 idx 页的识别结果写到这里。"""
    return os.path.join(pages_dir, "page_%02d_ocr.md" % idx)


def _check_source_ext(src_path):
    ext = os.path.splitext(src_path)[1].lower()
    if ext not in SUPPORTED_EXTS:
        raise ValueError("不支持的文件类型：%s（支持：%s）"
                         % (ext or "无扩展名", ", ".join(SUPPORTED_EXTS)))
    return ext


def render_pages(src_path, pages_dir=None, dpi=200, force=False):
    """把源文件渲染为逐页图片（PDF 逐页 PNG；单图 1 页，保留原扩展名），

    返回 [(idx, 页面图片路径)]。已存在的图片会**复用**（不重复渲染），便于断点续跑；
    `force=True` 时重新渲染 / 复制页面图片（重写已存在的 page_NN 图片），不动逐页稿。
    """
    ext = _check_source_ext(src_path)
    pages_dir = pages_dir_for(src_path, pages_dir)

    if ext != ".pdf":
        os.makedirs(pages_dir, exist_ok=True)
        dst = page_png_path(pages_dir, 1, ext)   # 保留真实扩展名（.jpg/.webp…）
        if force or not os.path.exists(dst):
            import shutil
            shutil.copyfile(src_path, dst)
        return [(1, dst)]

    try:
        import pymupdf
    except Exception:
        raise RuntimeError("渲染 PDF 需要 PyMuPDF：pip install PyMuPDF")
    os.makedirs(pages_dir, exist_ok=True)
    zoom = dpi / 72.0
    doc = pymupdf.open(src_path)
    pages = []
    try:
        for i, page in enumerate(doc):
            idx = i + 1
            png = page_png_path(pages_dir, idx)
            if force or not os.path.exists(png):
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
                pix.save(png)
            pages.append((idx, png))
    finally:
        doc.close()
    return pages


def plan_pages(src_path, pages_dir=None, dpi=200, force=False):
    """渲染 + 统计进度，并写 manifest.json。

    返回 dict: {pages, todo(未识别页号), done(已有稿页号), pages_dir, manifest}
    """
    pages_dir = pages_dir_for(src_path, pages_dir)
    pages = render_pages(src_path, pages_dir, dpi, force=force)
    todo, done = [], []
    for idx, _png in pages:
        (done if os.path.exists(page_draft_path(pages_dir, idx)) else todo).append(idx)

    manifest = {
        "src": os.path.abspath(src_path),
        "pages_dir": os.path.abspath(pages_dir),
        "total": len(pages),
        "pages": [{"page": idx, "png": os.path.abspath(png),
                   "draft": os.path.abspath(page_draft_path(pages_dir, idx))}
                  for idx, png in pages],
    }
    try:
        with open(os.path.join(pages_dir, MANIFEST_NAME), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return {"pages": pages, "todo": todo, "done": done,
            "pages_dir": pages_dir, "manifest": manifest}


def dry_plan_pages(src_path, pages_dir=None):
    """只统计进度（总页数 / 已识别 / 待识别），**不渲染、不写 manifest、不建目录**。"""
    ext = _check_source_ext(src_path)
    pages_dir = pages_dir_for(src_path, pages_dir)
    if ext == ".pdf":
        try:
            import pymupdf
        except Exception:
            raise RuntimeError("渲染 PDF 需要 PyMuPDF：pip install PyMuPDF")
        doc = pymupdf.open(src_path)
        try:
            total = doc.page_count
        finally:
            doc.close()
        png_ext = ".png"
    else:
        total = 1
        png_ext = ext
    pages = [(idx, page_png_path(pages_dir, idx, png_ext))
             for idx in range(1, total + 1)]
    todo, done = [], []
    for idx, _png in pages:
        (done if os.path.exists(page_draft_path(pages_dir, idx)) else todo).append(idx)
    return {"pages": pages, "todo": todo, "done": done,
            "pages_dir": pages_dir, "manifest": None}


def merge_drafts(pages_dir, out_path=None):
    """从磁盘逐页稿重建合并稿（**不依赖内存**）。返回 (md_text, missing_idx_list)。

    缺页**不静默**：missing 里逐页列出，由调用方显式处理。
    """
    idxs = []
    mpath = os.path.join(pages_dir, MANIFEST_NAME)
    if os.path.exists(mpath):
        try:
            m = json.load(open(mpath, encoding="utf-8"))
            idxs = [int(x["page"]) for x in m.get("pages", [])]
        except Exception:
            idxs = []
    # 逐页稿也要纳入（合并）：manifest 可能落后于磁盘上已有的逐页稿（如断点续跑）。
    import glob as _glob
    import re as _re
    for f in sorted(_glob.glob(os.path.join(pages_dir, "page_*_ocr.md"))):
        mm = _re.search(r"page_(\d+)_ocr\.md$", os.path.basename(f))
        if mm:
            idxs.append(int(mm.group(1)))
    idxs = sorted(set(idxs))

    blocks, missing = [], []
    for idx in idxs:
        dp = page_draft_path(pages_dir, idx)
        if os.path.exists(dp):
            t = open(dp, encoding="utf-8-sig").read().strip()
            blocks.append("<!-- 第 %d 页 -->" % idx)
            blocks.append(t)
            blocks.append("")
        else:
            missing.append(idx)
    md = "\n".join(blocks).strip()
    md = (md + "\n") if md else ""
    if out_path and md:
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            f.write(md)
    return md, missing


def organize(md):
    """过一遍版式自整理（md_reorganizer 最新修复版）。"""
    mr = _load("md_reorganizer")
    return mr.reorganize(md)


def default_out_path(src_path):
    """默认产物：与源文件同名的 `<源文件基名>.md`（同目录）。"""
    return os.path.splitext(os.path.abspath(src_path))[0] + ".md"


def handoff_text(src_path, plan):
    """生成给「当前模型」的作业单（纯文本，便于直接照做）。"""
    pd = plan["pages_dir"]
    L = []
    L.append("[视觉识别] 扫描页 → Markdown")
    L.append("  源文件: %s" % os.path.abspath(src_path))
    L.append("  页面图片目录: %s" % os.path.abspath(pd))
    L.append("  总页数 %d ；已识别 %d ；待识别 %d"
             % (len(plan["pages"]), len(plan["done"]), len(plan["todo"])))
    L.append("")
    L.append("  ▶ 请由你（当前模型）逐页读取下面的页面图片，把该页 Markdown 写入对应的 _ocr.md：")
    _img_of = {i: p for i, p in plan["pages"]}
    for idx in plan["todo"][:50]:
        L.append("       第 %d 页: 读 %s  ->  写 %s"
                 % (idx, _img_of.get(idx) or page_png_path(pd, idx),
                    page_draft_path(pd, idx)))
    if len(plan["todo"]) > 50:
        L.append("       ...（共 %d 页待识别，此处仅列前 50）" % len(plan["todo"]))
    L.append("     全部写完后重新运行本命令（或加 --merge）即可合并成整篇。")
    L.append("     合并时会自动过一遍版式自整理，产物为与源文件同名的 <基名>.md。")
    L.append("     ★ 已存在的逐页稿会自动跳过 ⇒ 中途中断可从断点继续，不会重做已完成页。")
    L.append("")
    L.append("  ▶ 本技能**不做 OCR，也不调用任何网关**：识别一律由具备视觉能力的模型完成。")
    L.append("     若你（当前模型）没有视觉能力：请使用者提供一个视觉模型的")
    L.append("     【模型名 / 网关地址 / 密钥】，由你自行调用它完成识别（本工具不做 OCR、")
    L.append("     不含网关调用代码）；或切换到具备视觉能力的模型后重跑。")
    return "\n".join(L)


def _do_merge(a, pdir, src_path=None, out_path=None):
    """把逐页稿合并成整篇 → 自整理 → 写成与源文件同名的 .md。返回进程码。"""
    if src_path is None:
        src_path = a.src
    if out_path is None:
        out_path = a.output or default_out_path(src_path)
    no_clean = getattr(a, "no_clean", False)
    if no_clean:
        sys.stderr.write("[警告] --no-clean 仅用于调试：本次产物为**未整理**稿，请勿直接交付。\n")
    md, missing = merge_drafts(pdir)
    if missing:
        sys.stderr.write("[错误] 以下页缺逐页稿，未合并：%s\n" % ", ".join(map(str, missing)))
        sys.stderr.write("[错误] 请补齐后重跑；缺页不会被静默跳过。\n")
        return 1
    if not md.strip():
        sys.stderr.write("[错误] 逐页稿全为空，合并结果为空（%s）。\n" % pdir)
        return 1
    # 交付产物必须已自整理；整理失败时宁可报错不产出，也不交付未整理稿。
    if not no_clean:
        try:
            md = organize(md)
        except Exception as e:
            sys.stderr.write("[错误] 版式自整理失败：%s\n" % e)
            sys.stderr.write("[错误] 为遵守「产物必须已自整理」，本次不写盘；请修复后重跑。\n")
            return 1
    try:
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            f.write(md)
    except Exception as e:
        sys.stderr.write("[错误] 写入失败 %s: %s\n" % (out_path, e))
        return 1
    sys.stderr.write("[完成] 已写%s: %s\n"
                     % ("（已自整理）" if not no_clean else "（未整理）", out_path))
    return 0


# ================= 批量（--dir）：递归扫描 + 断点续跑 + 汇总 =================

def normalize_exts(ext_spec):
    """解析 --ext（逗号分隔，如 `.pdf,.png`）。返回 (有效扩展名集合, 被忽略的未知扩展名列表)。"""
    if ext_spec is None:
        return set(SUPPORTED_EXTS), []
    valid, unknown = set(), []
    for raw in ext_spec.split(","):
        e = raw.strip().lower()
        if not e:
            continue
        if not e.startswith("."):
            e = "." + e
        if e in SUPPORTED_EXTS:
            valid.add(e)
        else:
            unknown.append(e)
    if not valid:
        raise ValueError("不支持的扩展名：%s（支持：%s）"
                         % (ext_spec, ", ".join(SUPPORTED_EXTS)))
    return valid, unknown


def discover_sources(directory, exts=None):
    """递归列出目录下支持的 PDF / 图片（按路径排序，结果稳定）。"""
    allowed = set(exts) if exts else set(SUPPORTED_EXTS)
    found = []
    for root, dirs, files in os.walk(directory):
        # 跳过逐页工作目录（`_pages/` 里是渲染产物，不能当成新的源文件）
        dirs[:] = sorted(d for d in dirs if d != PAGES_DIRNAME)
        for name in sorted(files):
            if os.path.splitext(name)[1].lower() in allowed:
                found.append(os.path.join(root, name))
    return found


def _batch_pages_dir(a, src_path):
    """批量模式下每个源文件各自的页稿目录（`--pages-dir` 给定时按其下再分基名）。"""
    if getattr(a, "pages_dir", None):
        stem = os.path.splitext(os.path.basename(src_path))[0]
        return os.path.join(a.pages_dir, stem)
    return pages_dir_for(src_path, None)


def _batch_out_path(a, src_path):
    out_dir = getattr(a, "out_dir", None)
    if out_dir:
        stem = os.path.splitext(os.path.basename(src_path))[0]
        return os.path.join(out_dir, stem + ".md")
    return default_out_path(src_path)


def _file_progress_line(src_path, total, done, todo, suffix=""):
    return ("  文件: %s（总页数 %d；已识别 %d；待识别 %d）%s\n"
            % (src_path, total, done, todo, suffix))


def _emit_json(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _new_summary(total=0):
    return {"processed": 0, "skipped": 0, "failed": 0,
            "total": total, "pages_todo": 0, "pages_done": 0}


def _validate_out_dir(out_dir, create=True):
    if not out_dir:
        return None
    try:
        if os.path.exists(out_dir) and not os.path.isdir(out_dir):
            return "--out 不是目录：%s" % out_dir
        if create:
            os.makedirs(out_dir, exist_ok=True)
            if not os.access(out_dir, os.W_OK):
                return "输出目录不可写：%s" % out_dir
    except OSError as e:
        return "输出目录不可用 %s: %s" % (out_dir, e)
    return None


def run_batch(a, exts):
    """批量处理 --dir 目录。返回 (退出码, json 摘要)。"""
    files = discover_sources(a.dir, exts)
    summary = _new_summary(len(files))
    if not files:
        sys.stderr.write("[提示] 目录中没有可处理的文件：%s\n" % a.dir)
        if getattr(a, "json_output", False):
            _emit_json(summary)
        return 0, summary

    out_err = _validate_out_dir(getattr(a, "out_dir", None), create=not a.dry_run)
    if out_err:
        sys.stderr.write("[错误] %s\n" % out_err)
        summary["failed"] = len(files)
        if getattr(a, "json_output", False):
            _emit_json(summary)
        return 1, summary

    failures = []
    handoff_parts = []

    for src in files:
        pdir = _batch_pages_dir(a, src)
        try:
            if a.merge:
                plan = dry_plan_pages(src, pdir)
                total, done, todo = (len(plan["pages"]), len(plan["done"]),
                                     len(plan["todo"]))
                sys.stderr.write(_file_progress_line(src, total, done, todo))
                summary["pages_done"] += done
                summary["pages_todo"] += todo
                if todo:
                    reason = "缺逐页稿页：%s" % ", ".join(map(str, todo))
                    failures.append((src, reason))
                    summary["failed"] += 1
                    sys.stderr.write("[失败] %s: %s\n" % (src, reason))
                    continue
                summary["skipped"] += 1
                rc = _do_merge(a, pdir, src_path=src, out_path=_batch_out_path(a, src))
                if rc != 0:
                    summary["failed"] += 1
                    failures.append((src, "合并失败"))
                continue

            if a.dry_run:
                plan = dry_plan_pages(src, pdir)
                total, done, todo = (len(plan["pages"]), len(plan["done"]),
                                     len(plan["todo"]))
                sys.stderr.write(_file_progress_line(src, total, done, todo,
                                                     "（dry-run，不落盘）"))
                summary["pages_done"] += done
                summary["pages_todo"] += todo
                if not plan["todo"]:
                    summary["skipped"] += 1
                continue

            # 逐页稿已齐且未强制重渲染：无需渲染，直接跳过（或自动合并）
            if not a.force:
                pre = dry_plan_pages(src, pdir)
                if not pre["todo"]:
                    total = len(pre["pages"])
                    done = len(pre["done"])
                    summary["pages_done"] += done
                    summary["skipped"] += 1
                    sys.stderr.write(_file_progress_line(src, total, done, 0,
                                                         "（逐页稿已齐，跳过渲染）"))
                    if a.render_only:
                        sys.stderr.write("[视觉识别] 全部 %d 页逐页稿已就绪：%s\n"
                                         % (total, src))
                        continue
                    rc = _do_merge(a, pdir, src_path=src,
                                   out_path=_batch_out_path(a, src))
                    if rc != 0:
                        summary["failed"] += 1
                        failures.append((src, "合并失败"))
                    continue

            plan = plan_pages(src, pdir, a.dpi, force=a.force)
            total, done, todo = (len(plan["pages"]), len(plan["done"]),
                                 len(plan["todo"]))
            summary["pages_done"] += done
            summary["pages_todo"] += todo
            summary["processed"] += 1
            sys.stderr.write(_file_progress_line(
                src, total, done, todo, "（已重新渲染）" if a.force else ""))

            if todo:
                handoff_parts.append(handoff_text(src, plan))
            elif a.render_only:
                sys.stderr.write("[视觉识别] 全部 %d 页逐页稿已就绪：%s\n"
                                 % (total, src))
            else:
                sys.stderr.write("[视觉识别] 全部 %d 页逐页稿已就绪，直接合并：%s\n"
                                 % (total, src))
                rc = _do_merge(a, pdir, src_path=src,
                               out_path=_batch_out_path(a, src))
                if rc != 0:
                    summary["failed"] += 1
                    failures.append((src, "合并失败"))
        except Exception as e:  # noqa: BLE001 —— 单个文件失败不中断整批
            summary["failed"] += 1
            failures.append((src, str(e)))
            sys.stderr.write("[失败] %s: %s\n" % (src, e))

    if handoff_parts:
        sys.stderr.write("\n\n".join(handoff_parts) + "\n")
    if failures:
        sys.stderr.write("[失败列表]\n")
        for src, reason in failures:
            sys.stderr.write("  - %s: %s\n" % (src, reason))

    if getattr(a, "json_output", False):
        _emit_json(summary)
    if summary["failed"]:
        rc = 1
    elif a.dry_run:
        rc = 0
    elif summary["pages_todo"]:
        rc = 2
    else:
        rc = 0
    return rc, summary


def _run_single(a):
    src = a.src
    if not os.path.isfile(src):
        sys.stderr.write("[错误] 源文件不存在：%s\n" % src)
        return 1
    try:
        _check_source_ext(src)
    except ValueError as e:
        sys.stderr.write("[错误] %s\n" % e)
        return 1

    pdir = pages_dir_for(src, a.pages_dir)
    summary = _new_summary(1)

    if a.dry_run:
        try:
            plan = dry_plan_pages(src, a.pages_dir)
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[错误] %s\n" % e)
            summary["failed"] = 1
            if getattr(a, "json_output", False):
                _emit_json(summary)
            return 1
        total, done, todo = len(plan["pages"]), len(plan["done"]), len(plan["todo"])
        sys.stderr.write(_file_progress_line(src, total, done, todo,
                                             "（dry-run，不落盘）"))
        summary["pages_done"] = done
        summary["pages_todo"] = todo
        if not todo:
            summary["skipped"] = 1
        if getattr(a, "json_output", False):
            _emit_json(summary)
        return 0

    if a.merge:
        rc = _do_merge(a, pdir)
        if rc == 0:
            summary["skipped"] = 1
        else:
            summary["failed"] = 1
        if getattr(a, "json_output", False):
            _emit_json(summary)
        return rc

    try:
        plan = plan_pages(src, a.pages_dir, a.dpi, force=a.force)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[错误] %s\n" % e)
        summary["failed"] = 1
        if getattr(a, "json_output", False):
            _emit_json(summary)
        return 1
    summary["processed"] = 1
    summary["pages_done"] = len(plan["done"])
    summary["pages_todo"] = len(plan["todo"])

    if a.render_only:
        if not plan["todo"]:
            sys.stderr.write("[视觉识别] 全部 %d 页逐页稿已就绪。\n" % len(plan["pages"]))
            if getattr(a, "json_output", False):
                _emit_json(summary)
            return 0
        sys.stderr.write(handoff_text(src, plan) + "\n")
        if getattr(a, "json_output", False):
            _emit_json(summary)
        return 2

    if not plan["todo"]:
        sys.stderr.write("[视觉识别] 全部 %d 页逐页稿已就绪，直接合并。\n"
                         % len(plan["pages"]))
        rc = _do_merge(a, pdir)
        if rc != 0:
            summary["failed"] = 1
        if getattr(a, "json_output", False):
            _emit_json(summary)
        return rc
    sys.stderr.write(handoff_text(src, plan) + "\n")
    if getattr(a, "json_output", False):
        _emit_json(summary)
    return 2


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="扫描/图片 → Markdown（由当前模型看图识别；不做 OCR、不走网关）")
    ap.add_argument("src", nargs="?", default=None,
                    help="扫描型 PDF 或图片（png/jpg/jpeg/webp）；传了它即按单文件处理")
    ap.add_argument("--dir", default=None,
                    help="批量处理目录下的 PDF / 图片（默认递归，配合 --ext 过滤）")
    ap.add_argument("--ext", default=None,
                    help="批量模式按扩展名过滤，逗号分隔，如 --ext .pdf,.png")
    ap.add_argument("-o", "--output", default=None,
                    help="单文件输出 .md（默认与源文件同名的 <基名>.md）")
    ap.add_argument("--out", dest="out_dir", default=None,
                    help="批量模式合并稿输出目录（默认与源文件同目录、<基名>.md）")
    ap.add_argument("--pages-dir", default=None,
                    help="逐页工作目录（单文件默认 <源文件目录>/_pages/<基名>/）")
    ap.add_argument("--dpi", type=int, default=200, help="PDF 渲染 DPI（默认 200）")
    ap.add_argument("--force", action="store_true",
                    help="重新渲染页面（重写已存在的 page_NN 图片），不删除逐页稿")
    ap.add_argument("--dry-run", action="store_true",
                    help="只列出将处理的文件与页数进度，不渲染、不写 manifest、不改任何文件")
    ap.add_argument("--json", dest="json_output", action="store_true",
                    help="stdout 输出一行 JSON 摘要（人类日志走 stderr）")
    ap.add_argument("--render-only", action="store_true",
                    help="只渲染页面并打印作业单（交给当前模型看图），不做合并")
    ap.add_argument("--merge", action="store_true",
                    help="把已落盘的逐页稿合并成整篇（自整理后写成 <基名>.md）")
    ap.add_argument("--no-clean", action="store_true",
                    help="【仅调试】合并时不套用版式自整理；产物为未整理稿，勿直接交付")
    a = ap.parse_args(argv)

    if not a.src and not a.dir:
        ap.error("请提供源文件（src）或批量目录（--dir）")

    # 传了 src 仍按单文件处理（即使同时给了 --dir）
    if a.src:
        return _run_single(a)

    if not os.path.exists(a.dir):
        sys.stderr.write("[错误] 目录不存在：%s\n" % a.dir)
        if a.json_output:
            _emit_json(_new_summary(0))
        return 1
    if not os.path.isdir(a.dir):
        sys.stderr.write("[错误] 不是目录：%s\n" % a.dir)
        if a.json_output:
            _emit_json(_new_summary(0))
        return 1

    try:
        exts, unknown = normalize_exts(a.ext)
    except ValueError as e:
        sys.stderr.write("[错误] %s\n" % e)
        if a.json_output:
            _emit_json(_new_summary(0))
        return 1
    for e in unknown:
        sys.stderr.write("[警告] 忽略不支持的扩展名：%s\n" % e)

    rc, _summary = run_batch(a, exts)
    return rc


if __name__ == "__main__":
    sys.exit(main())
