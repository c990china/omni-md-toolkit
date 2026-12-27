#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reproducible micro-benchmarks for omni-md-toolkit.

Generates synthetic DOCX / PPTX / PDF / Markdown samples in a temporary
directory, runs the real CLI entry points end to end, and prints median timings
plus environment metadata. No external sample files are used.

Usage:
    python benchmarks/benchmark.py
    python benchmarks/benchmark.py --runs 5
    python benchmarks/benchmark.py --json

Results depend heavily on CPU, disk and installed dependency versions; record
the printed environment block together with any numbers you publish.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
EXAMPLES = ROOT / "examples"


def _versions() -> dict[str, str]:
    names = [
        "omni-md-toolkit",
        "markitdown",
        "python-docx",
        "python-pptx",
        "PyMuPDF",
        "pdfplumber",
        "pandas",
    ]
    out: dict[str, str] = {}
    for name in names:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "not installed"
    return out


def _env_info() -> dict[str, object]:
    return {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "packages": _versions(),
    }


def _run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    src = str(ROOT / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()
        detail = tail[-1] if tail else "no output"
        raise RuntimeError(f"command failed rc={proc.returncode}: {' '.join(cmd)}: {detail}")
    return proc


def _make_docx(path: Path) -> None:
    from docx import Document

    doc = Document()
    doc.add_heading("性能基准报告", level=1)
    for i in range(60):
        doc.add_paragraph(
            f"第 {i + 1} 段正文：本段用于测量 DOCX 段落抽取与中文版式整理的开销。"
        )
    for t in range(8):
        doc.add_heading(f"数据表 {t + 1}", level=2)
        table = doc.add_table(rows=6, cols=4)
        table.style = "Table Grid"
        for r in range(6):
            for c in range(4):
                table.cell(r, c).text = f"R{r + 1}C{c + 1}"
    doc.save(str(path))


def _make_pptx(path: Path) -> None:
    from pptx import Presentation

    prs = Presentation()
    for i in range(21):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = f"第 {i + 1} 页标题"
        tf = slide.placeholders[1].text_frame
        tf.text = f"要点 {i + 1}-1：本项目旨在验证转换链路稳定性。"
        for j in range(2, 5):
            p = tf.add_paragraph()
            p.text = f"要点 {i + 1}-{j}：这是用于基准测试的正文段落。"
        slide.notes_slide.notes_text_frame.text = (
            f"第 {i + 1} 页演讲者备注：备注属于内容，必须同页抽取并保留。"
        )
    prs.save(str(path))


def _make_pdf(path: Path) -> None:
    import fitz

    doc = fitz.open()
    doc.new_page()
    page = doc.load_page(0)
    page.insert_text(fitz.Point(72, 100), "Performance Benchmark", fontsize=26, fontname="hebo")
    page.insert_textbox(
        fitz.Rect(72, 150, 520, 700),
        "1 Introduction\n"
        "This paragraph is generated for the PDF extraction benchmark.\n"
        "1.1 Scope\n"
        "The benchmark covers text extraction and layout normalisation.",
        fontsize=11,
        fontname="helv",
    )
    for i in range(2, 13):
        page = doc.new_page()
        page.insert_textbox(
            fitz.Rect(72, 72, 520, 700),
            f"{i} Section {i}\n"
            f"{i}.1 Detail\n"
            f"Page {i} contains Latin body text for the benchmark run.\n"
            "It verifies that numbered headings and paragraphs are extracted.",
            fontsize=11,
            fontname="helv",
        )
    doc.save(str(path))
    doc.close()


def _make_markdown(path: Path) -> None:
    lines = ["# 性能基准文档", ""]
    for i in range(1, 201):
        lines += [f"## 第 {i} 节", ""]
        lines += [
            f"这是第 {i} 节的正文段落，用于测量版式自整理与质量门禁的吞吐量。",
            "",
            "| 指标 | 数值 |",
            "| --- | --- |",
            f"| 序号 | {i} |",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _timed(func, runs: int) -> list[float]:
    values: list[float] = []
    for i in range(runs):
        t0 = time.perf_counter()
        func(i)
        values.append((time.perf_counter() - t0) * 1000.0)
    return values


def run_benchmarks(runs: int) -> dict[str, object]:
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="omdt_bench_") as tmp:
        tmp_path = Path(tmp)

        docx_path = tmp_path / "bench.docx"
        _make_docx(docx_path)
        docx_bytes = docx_path.stat().st_size

        pptx_path = tmp_path / "bench.pptx"
        _make_pptx(pptx_path)
        pptx_bytes = pptx_path.stat().st_size

        pdf_path = tmp_path / "bench.pdf"
        _make_pdf(pdf_path)
        pdf_bytes = pdf_path.stat().st_size

        md_path = tmp_path / "bench.md"
        _make_markdown(md_path)
        md_bytes = md_path.stat().st_size

        def convert_case(name: str, src: Path, size: int, unit: str, count: int) -> None:
            def run_once(i: int) -> None:
                out_dir = tmp_path / f"out_{name}_{i}"
                if out_dir.exists():
                    shutil.rmtree(out_dir, ignore_errors=True)
                out_dir.mkdir(parents=True, exist_ok=True)
                out_md = out_dir / f"{src.stem}.md"
                _run([sys.executable, str(SCRIPTS / "convert.py"), str(src),
                      "-o", str(out_md), "--no-gate"])

            timings = _timed(run_once, runs)
            results.append({
                "name": name,
                "command": f"python scripts/convert.py {src.name} -o out/{src.stem}.md --no-gate",
                "input": f"{size} bytes, {count} {unit}",
                "runs_ms": [round(v, 1) for v in timings],
                "median_ms": round(statistics.median(timings), 1),
            })

        convert_case("docx_convert", docx_path, docx_bytes, "blocks", 68)
        convert_case("pptx_convert", pptx_path, pptx_bytes, "slides", 21)
        convert_case("pdf_text_extract", pdf_path, pdf_bytes, "pages", 12)

        def reorganize_once(i: int) -> None:
            work = tmp_path / f"reorg_{i}.md"
            shutil.copyfile(md_path, work)
            _run([sys.executable, str(SCRIPTS / "md_reorganizer.py"), str(work)])

        timings = _timed(reorganize_once, runs)
        results.append({
            "name": "md_reorganizer",
            "command": "python scripts/md_reorganizer.py bench.md",
            "input": f"{md_bytes} bytes, 200 sections",
            "runs_ms": [round(v, 1) for v in timings],
            "median_ms": round(statistics.median(timings), 1),
        })

        def lint_once(i: int) -> None:
            work = tmp_path / f"lint_{i}.md"
            shutil.copyfile(md_path, work)
            _run([sys.executable, str(SCRIPTS / "md_lint.py"), str(work)])

        timings = _timed(lint_once, runs)
        results.append({
            "name": "md_lint",
            "command": "python scripts/md_lint.py bench.md",
            "input": f"{md_bytes} bytes, 200 sections",
            "runs_ms": [round(v, 1) for v in timings],
            "median_ms": round(statistics.median(timings), 1),
        })

        def rag_once(i: int) -> None:
            out_dir = tmp_path / f"rag_{i}"
            if out_dir.exists():
                shutil.rmtree(out_dir, ignore_errors=True)
            _run([sys.executable, str(EXAMPLES / "rag_ingest.py"),
                  "--demo", "--chunks", "-o", str(out_dir), "--max-chars", "1200"])

        timings = _timed(rag_once, runs)
        results.append({
            "name": "rag_ingest_demo_chunks",
            "command": "python examples/rag_ingest.py --demo --chunks -o out --max-chars 1200",
            "input": "3 synthetic files (.md / .txt / .csv)",
            "runs_ms": [round(v, 1) for v in timings],
            "median_ms": round(statistics.median(timings), 1),
        })

    return {"environment": _env_info(), "runs": runs, "results": results}


def _print_report(data: dict[str, object]) -> None:
    env = data["environment"]
    assert isinstance(env, dict)
    print("Environment")
    print(f"  time (UTC): {env['timestamp_utc']}")
    print(f"  platform  : {env['platform']} ({env['machine']})")
    print(f"  processor : {env['processor'] or 'n/a'}")
    print(f"  cpu_count : {env['cpu_count']}")
    print(f"  python    : {env['python']}")
    packages = env["packages"]
    assert isinstance(packages, dict)
    for name, version in packages.items():
        print(f"  {name}: {version}")
    print()
    print(f"Benchmark results ({data['runs']} runs each, milliseconds)")
    print("| scenario | input | median ms | min ms | max ms | runs ms |")
    print("| --- | --- | ---: | ---: | ---: | --- |")
    results = data["results"]
    assert isinstance(results, list)
    for item in results:
        runs = item["runs_ms"]
        assert isinstance(runs, list)
        print(
            f"| {item['name']} | {item['input']} | {item['median_ms']} | "
            f"{min(runs)} | {max(runs)} | {', '.join(str(v) for v in runs)} |"
        )
    print()
    print("Reproduce with: python benchmarks/benchmark.py --runs " + str(data["runs"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run reproducible omni-md-toolkit benchmarks.")
    parser.add_argument("--runs", type=int, default=3, help="number of timed runs per scenario (default: 3)")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args(argv)
    if args.runs < 1:
        print("Error: --runs must be >= 1", file=sys.stderr)
        return 2
    data = run_benchmarks(args.runs)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        _print_report(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
