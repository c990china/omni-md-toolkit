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
| Chinese typography comes out messy | A 20+ step layout normaliser plus a 41-rule quality gate |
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
omni-md-toolkit md_lint "a.md" --source "a.docx"      # the 41-rule gate, with character-level loss check
```

The chain is fully automatic: **convert → images to disk → layout normalise → ad/watermark cleanup → 41-rule gate**. A failing step is reported explicitly; an un-normalised draft is never presented as a finished product.

### Scanned PDFs and images: two passes

```bash
omni-md-toolkit convert "scan.pdf"     # pass 1: renders pages and prints a work sheet (exit code 3 = waiting for you)
# the vision model reads each page image and writes _pages/<name>/page_NN_ocr.md
omni-md-toolkit convert "scan.pdf"     # pass 2: rerun — pages are merged, normalised and gated
```

Finished pages are skipped automatically, so you can resume at any time.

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
omni-md-toolkit md_lint "a.md" --source "src.docx"        # gate: 9 E + 26 W + 6 I rules; --json for machines; --strict fails on any W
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

## Offline browser demo

Open [`docs/demo.html`](docs/demo.html) directly in your browser (no Python or server required) to try `.csv` / `.txt` / `.md` → Markdown conversion with rendered preview and `.md` download. It is a single self-contained file with zero external requests—all conversion happens locally in the browser with no uploads.

## RAG ingestion example

`examples/rag_ingest.py` uses only the standard library and `omni-md-toolkit` to convert a folder of documents to Markdown alongside a JSONL metadata sidecar (`source`, `output`, `title`, `char_count`, `plain_text_length`). Pass `--chunks` (with optional `--max-chars`, default `1200`) to also emit heading-aware chunks to `chunks.jsonl` (`text`, `heading_path`, `source`, `chunk_index`, `char_count`). Single fenced code blocks, tables, or paragraphs larger than `--max-chars` are kept intact rather than split mid-block.

```bash
python examples/rag_ingest.py --demo                                    # offline synthetic demo
python examples/rag_ingest.py --demo --chunks --max-chars 1200          # also emit chunks.jsonl
python examples/rag_ingest.py ./docs -o ./rag_out --recursive --chunks  # convert a folder
```

See [examples/README.md](examples/README.md) for the full examples index (including LangChain / LlamaIndex / Haystack examples).
Those three framework examples are **mock / not connected to the real framework** data-shape demos and are not validated against the real frameworks.

## RAG framework integrations (optional dependencies)

`omni_md_toolkit.integrations` provides three **real** adapters built on the `chunking` kernel. All third-party imports are lazy: `omni_md_toolkit` itself gains no new dependency and importing an adapter never imports the framework. Calling an adapter without its framework installed raises a clear `ImportError` with an install hint.

```bash
pip install "omni-md-toolkit[rag]"   # langchain-core + llama-index-core + haystack-ai
```

| Adapter | Entry point | Output | Key methods |
|---|---|---|---|
| LangChain | `integrations.langchain.OmniMdLoader(path_or_dir, chunk=...)` | `langchain_core.documents.Document(page_content, metadata)` | `load()` / `lazy_load()` |
| LlamaIndex | `integrations.llama_index.OmniMdReader(path_or_dir, chunk=...)` | `llama_index.core.schema.Document(text, metadata)` | `load_data()` / `lazy_load_data()` |
| Haystack | `integrations.haystack.OmniMdConverter(path_or_dir, chunk=...)` | `{"content", "meta"}` (feed directly to `haystack.Document`) | `convert()` / `run()` / `to_documents()` |

`metadata` always includes `source`, `heading_path`, `chunk_index`, `char_start`, `char_end`, and `token_count`. `path_or_dir` accepts a single file or a directory (recursively scanned for `.md` / `.markdown`), and `chunk` accepts `None`, an `int` (`max_chars`), a strategy name, or a dict of `chunk_markdown` options. The three entry points can also be imported lazily from `omni_md_toolkit.integrations`.

Minimal examples live in [examples/integrations/README.md](examples/integrations/README.md) (they print an install hint and exit with code 0 when the framework is missing):

```bash
python examples/integrations/langchain_example.py
python examples/integrations/llama_index_example.py
python examples/integrations/haystack_example.py
```

## Contributing

Please [open an issue from a template](https://github.com/c990china/omni-md-toolkit/issues/new/choose) with a minimal reproducible file and the full output (redact private documents first). To work on the code: `pip install -e ".[dev]"`, then `pytest` (355 tests). See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) · Copyright (c) 2026 c990china. Third-party components keep their own licenses — see [NOTICE.md](NOTICE.md); PyMuPDF is AGPL-3.0 / commercial dual-licensed.
