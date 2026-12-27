# omni-md-toolkit · All-format to Markdown toolkit

[![CI](https://github.com/c990china/omni-md-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/c990china/omni-md-toolkit/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%E2%80%93%203.14-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/omni-md-toolkit)](https://pypi.org/project/omni-md-toolkit/)

**Turn any document into clean, well-formed, human-reviewable Markdown.**

[中文说明](README.md) · [Contributing](CONTRIBUTING.md) · [FAQ](FAQ.md) · [Architecture](docs/ARCHITECTURE.md) · [Performance](docs/PERFORMANCE.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

Word / Excel / PowerPoint / PDF (text and scanned) / images / web pages / email / legacy `.doc` / **Kindle e-books (azw3 / mobi / kf8 / epub)** — drop a file in and get a tidy `<name>.md` with tables intact and images saved next to it. Built on Microsoft's [markitdown](https://github.com/microsoft/markitdown) for the generic formats, with local engines for everything that markitdown handles poorly.

## Why it exists

| Pain point | What this toolkit does |
|---|---|
| Word merged cells get flattened | `gridSpan` / `vMerge` restored as real rowspan/colspan |
| Nobody handles legacy `.doc` | Converted to `.docx` through Word COM (Windows), then the docx pipeline |
| PPTX exports lose **speaker notes** | Notes are extracted on the same slide, as a blockquote — notes are content |
| Chinese typography comes out messy | A 20+ step layout normaliser plus a 34-rule quality gate |
| Scanned PDFs need an OCR key | **No OCR, no API calls**: pages are rendered to images and the vision model you are already using writes the text |
| markitdown's epub branch silently drops the body | E-books go through a local unpack engine (spine order respected) |

## Supported formats

| Category | Formats | Engine |
|---|---|---|
| Documents | `.docx` | Local engine (merged cells, images to disk) |
| Documents | `.doc` (Word 97-2003) | Word COM → docx pipeline |
| Slides | `.pptx` | Local engine (shape ordering, speaker notes, images) |
| Spreadsheets / data | `.xlsx` `.xls` `.csv` | markitdown (pandas fallback) |
| Web / mail / other | `.html` `.msg` `.rtf` `.odt` `.txt` `.md` | markitdown / direct read |
| PDF | text PDFs | Local column clustering (multi-column, numbered headings, CID cleanup) |
| PDF | scanned PDFs / plain images | Render pages → the current vision model writes them |
| E-books | `.azw3` `.mobi` `.kf8` `.epub` | Local unpack + XHTML DOM extraction |

## Install

Python 3.10 – 3.14 (the range [markitdown](https://github.com/microsoft/markitdown) supports).

```bash
pip install omni-md-toolkit                       # adds the omni-md-toolkit command (alias: omdt)

# uv: markitdown[all] pins a pre-release of azure-ai-contentunderstanding, and uv does not
#     allow pre-releases unless asked (pip does it automatically)
uv tool install --prerelease allow omni-md-toolkit

# dependencies only — keeps the `python scripts/<name>.py` usage (handy when an AI assistant follows SKILL.md)
git clone https://github.com/c990china/omni-md-toolkit.git
pip install -r requirements.txt
```

`omni-md-toolkit <command>` runs one of the 14 scripts with its arguments passed through unchanged; `python -m omni_md_toolkit …` and `python scripts/<command>.py …` are equivalent. `omni-md-toolkit list` shows every command.

## Quick start

```bash
omni-md-toolkit convert "report.docx"                 # one file → <name>.md next to it
omni-md-toolkit pipeline "D:\inbox" --skip-exists     # a whole folder, resumable
omni-md-toolkit md_lint "a.md" --source "a.docx"      # the 34-rule gate, with character-level loss check
```

The chain is fully automatic: **convert → images to disk → layout normalise → ad/watermark cleanup → 34-rule gate**. A failing step is reported explicitly; an un-normalised draft is never presented as a finished product.

### Scanned PDFs and images: two passes

```bash
omni-md-toolkit convert "scan.pdf"     # pass 1: renders pages and prints a work sheet (exit code 3 = waiting for you)
# the vision model reads each page image and writes _pages/<name>/page_NN_ocr.md
omni-md-toolkit convert "scan.pdf"     # pass 2: rerun — pages are merged, normalised and gated
```

Finished pages are skipped automatically, so you can resume at any time.

## Offline browser demo

Open [docs/demo.html](docs/demo.html) to try it locally in your browser: drop or pick a
`.txt` / `.md` / `.csv` file, preview the converted Markdown, and download it. Everything runs
in browser memory — no uploads and no external API calls. For DOCX / PPTX / PDF / EPUB and
other formats, use the Python CLI.

## RAG ingestion example

Convert a folder of documents to Markdown plus a JSONL metadata sidecar (source, output, title,
character count, plain-text length), ready for chunking and embedding. The example uses only the
standard library and this package — see [examples/rag_ingest.py](examples/rag_ingest.py):

```bash
# Offline demo with synthetic .md / .txt / .csv inputs
python examples/rag_ingest.py --demo -o ./rag_demo_out

# Your own folder (--recursive scans subdirectories)
python examples/rag_ingest.py ./docs -o ./rag_out --recursive

# Also emit heading-aware chunks to chunks.jsonl (--max-chars defaults to 1200)
python examples/rag_ingest.py ./docs -o ./rag_out --recursive --chunks --max-chars 1200
```

Each source file becomes a same-named `.md`, plus a `manifest.jsonl` with one metadata record per
line. With `--chunks`, a `chunks.jsonl` is also written: heading-aware chunks, one per line with
`text`, `heading_path`, `source`, `chunk_index`, and `char_count`, targeting at most `--max-chars`
(default 1200) per chunk; a single oversized code fence, table, or paragraph is kept intact. Use `--no-gate` for table-like files without an H1 (e.g. CSV); the demo enables it by default.

## Design: two stages

**Stage 1 (scripts — deterministic, free, reproducible)** owns layout: join broken lines, set heading levels, strip headers and footers, collapse blank lines.
**Stage 2 (an LLM — needs judgement)** owns semantics: compare against the original, restore genuinely lost content, rebuild tables, fix false headings.

```bash
omni-md-toolkit llm_review "source.docx"      # prints the list of items that need a human/LLM check
```

Keep the order: if the model edits first, the next normalise pass undoes its fixes.

## Handy sub-commands

```bash
omni-md-toolkit md_reorganizer "a.md"                     # layout normalisation (idempotent, run once)
omni-md-toolkit md_lint "a.md" --source "src.docx"        # gate: 7 E + 23 W + 4 I rules; --json for machines
omni-md-toolkit fix_tables "a.md"                         # repair broken Markdown tables (preview; --apply to write)
omni-md-toolkit docx_pptx_to_md pptx "slides.pptx"        # slides + speaker notes
omni-md-toolkit media_extract image "imgs" --recognize    # extract images, get an alt-text work sheet
omni-md-toolkit ad_clean "a.md"                           # remove ad / watermark lines
```

`标题黑名单.txt` is a user-maintained list of lines that must **not** be promoted to headings.

## Field record

- **GB/T 1.1—2020 standard PDF**: multi-column clustering and numbered-heading levels extracted directly.
- **21-slide PPTX**: all 21 speaker notes (~4000 characters) extracted on their slides.
- **Kindle e-book (azw3)**: gate result E0 / W0 / I0 with zero character loss; chapters follow the OPF spine, not file-name order.
- **19 HR process documents**: mermaid diagrams converged to single A4-portrait graphs (up to 17 nodes, 12 levels deep).

## Contributing

Please [open an issue from a template](https://github.com/c990china/omni-md-toolkit/issues/new/choose) with a minimal reproducible file and the full output (redact private documents first). To work on the code: `pip install -e ".[dev]"`, then `pytest`. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) · Copyright (c) 2026 c990china. Third-party components keep their own licenses — see [NOTICE.md](NOTICE.md); PyMuPDF is AGPL-3.0 / commercial dual-licensed.
