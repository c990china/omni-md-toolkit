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

### Additional input formats

Each script below runs standalone (`python scripts/<name>.py`) and is also registered as a same-named `omni-md-toolkit` sub-command. Pure standard library (YAML optionally uses pyyaml).

| Format | Script / sub-command | Notes and usage |
|---|---|---|
| `.eml` mail | `eml_to_md` | Headers + body (plain text preferred, HTML converted to MD) + attachment list; `eml_to_md <in.eml> [-o out.md] [--save-attachments DIR]` |
| `.srt` / `.vtt` subtitles | `subtitle_to_md` | Timestamped list, or `--merge-gap 1.5` to merge into paragraphs; `subtitle_to_md <in.srt\|vtt> [-o out.md] [--merge-gap 1.5]` |
| `.ipynb` Notebook | `ipynb_to_md` | Markdown cells verbatim + code blocks; `--with-outputs` keeps plain-text outputs, `--extract-images DIR` saves images; `ipynb_to_md <in.ipynb> [-o out.md] [--with-outputs]` |
| `.json` / `.xml` / `.yaml` | `structured_to_md` | Objects become key/value or heading trees, arrays of objects become GFM tables; `structured_to_md <in.json\|xml\|yaml> [-o out.md]` |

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

`omni-md-toolkit <command>` runs the matching script with its arguments passed through unchanged; `python -m omni_md_toolkit …` and `python scripts/<command>.py …` are equivalent. `omni-md-toolkit list` shows every command.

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

### Reverse conversion (md → HTML / DOCX)

Besides "any format → md", a cleaned Markdown file can be exported as shareable HTML / Word to close the loop:

```bash
# Markdown → self-contained single-file HTML (auto TOC, responsive styles, Chinese-friendly; pure standard library)
python scripts/md2html.py "report.md"                      # writes report.html
python scripts/md2html.py "report.md" -o "out.html" --title "Quarterly report"
python scripts/md2html.py "report.md" --no-toc --embed-images --css extra.css

# Markdown → Word (.docx) (heading styles, tables, code blocks, quotes, images; based on python-docx)
python scripts/md2docx.py "report.md"                      # writes report.docx
python scripts/md2docx.py "report.md" -o "out.docx" --font "Microsoft YaHei"
```

Without installing the package, run `python scripts/md2html.py` / `python scripts/md2docx.py` directly; after installing it is equivalent to `omni-md-toolkit md2html` / `omni-md-toolkit md2docx`. `--embed-images` inlines local images as base64 data URIs so a single HTML file can be shared; missing input, empty files or invalid UTF-8 produce a clear error and exit code 1.

`标题黑名单.txt` is the user-maintained exception list: the normaliser guesses headings heuristically and occasionally promotes a short body line — record it here and future runs stop misclassifying it (more thorough than fixing each output by hand).

## Developer experience and distribution

### Environment self-check doctor

Run a self-check after installing: Python version (3.10–3.14), key dependencies (markitdown / python-docx / python-pptx / PyMuPDF / pandas / openpyxl / bs4 / lxml / mobi), markitdown version, Windows Word COM and whether the current directory is writable:

```bash
omni-md-toolkit doctor
omni-md-toolkit doctor --json    # structured result for CI or scripts
```

It prints a PASS / WARN / FAIL table with fix commands; any FAIL exits 1, only WARN exits 0.

Shell completion can be generated directly (enumerates every sub-command, no side effects):

```bash
omni-md-toolkit completion bash >> ~/.bashrc
omni-md-toolkit completion zsh > ~/.zfunc/_omni-md-toolkit
omni-md-toolkit completion powershell | Out-File -Append $PROFILE
```

### Scripted calls (--json)

With `--json`, `convert` and `pipeline` write **exactly one JSON line to stdout** while human-readable logs go to stderr; the default human output is unchanged:

```bash
omni-md-toolkit convert "report.docx" --json
omni-md-toolkit pipeline "./inbox" --out ./out --json
```

The JSON summary contains inputs, output `.md` paths, exit codes and their meaning, duration, gate pass status and error messages (pipeline also includes per-file reports and statistics). Exit-code semantics are unchanged: 0 success / 1 failure / 2 waiting for the model / 3 gate untrusted.

### Concurrent batch processing (--jobs)

`pipeline` is single-threaded by default; `--jobs N` converts multiple files concurrently with a thread pool, while report and JSON summary order stay the same as single-threaded and failures are collected in a thread-safe way:

```bash
omni-md-toolkit pipeline "./inbox" --jobs 4
omni-md-toolkit pipeline "./inbox" --jobs 4 --fail-fast   # stop at the first failure
```

### Docker

The repository ships a `Dockerfile` (`python:3.12-slim`, running as non-root, entrypoint `omni-md-toolkit`) and `.dockerignore`:

```bash
docker build -t omni-md-toolkit .
docker run --rm -v "${PWD}:/work" omni-md-toolkit convert "report.docx"
docker run --rm -v "${PWD}:/work" omni-md-toolkit doctor
```

The mounted directory must be writable by the non-root user inside the container (on Linux add `--user "$(id -u):$(id -g)"`).

### Calling from GitHub Actions

Install it in a workflow and call it as a CLI or Python module:

```yaml
- uses: actions/setup-python@v7
  with:
    python-version: "3.12"
- run: python -m pip install omni-md-toolkit
- run: omni-md-toolkit doctor --json
- run: omni-md-toolkit pipeline ./docs --out ./md_out --jobs 2 --json
```

## Local full-text search (search)

Local full-text search over converted Markdown corpora, pure standard library with no external search engine — suitable for RAG preprocessing and manual proofreading:

```bash
python scripts/search_md.py --dir "corpus" --recursive "keyword"        # case-insensitive substring
python scripts/search_md.py --dir "corpus" -r --case "TODO"             # case-sensitive
python scripts/search_md.py --dir "corpus" -r --regex "chapter [0-9]+"  # regex (re.search)
python scripts/search_md.py --dir "corpus" -r --word "API"              # whole word
python scripts/search_md.py a.md b.md "keyword" --json --max-results 20 # explicit file list, structured output
python scripts/search_md.py --dir "corpus" -r "keyword" --count         # count hits only
python scripts/search_md.py --dir "corpus" -r "keyword" --files         # list matching files only
```

- Default output is one line per hit: `file:line: line text`; `--json` outputs an array of `{file, line_no, line, text}`.
- `--snippet N` shows at most N hits per file, `--max-results N` sets a global cap.
- Automatically skips binary files and files larger than `--max-file` (default 5MB); UTF-8 decoding is tolerant.
- No hits exit 0 and print "not found"; missing directory / invalid regex exit 1 with a clear error.
- Also registered as a sub-command: `omni-md-toolkit search_md --dir "corpus" -r "keyword"`.

## Corpus statistics (corpus_stats)

An overview of a Markdown corpus directory to judge corpus size and quality and guide chunking parameters (pure standard library, read-only scan, never modifies files):

```bash
python scripts/corpus_stats.py --dir ./docs                     # human-readable overview table
python scripts/corpus_stats.py --dir ./docs --recursive --json  # recursive + structured JSON
python scripts/corpus_stats.py a.md b.md --lang                 # explicit file list + ZH/EN ratio
python scripts/corpus_stats.py --dir ./docs --csv stats.csv     # per-file CSV details
python scripts/corpus_stats.py --dir ./docs --chunk-preview --chunk-max-chars 1200
```

It reports: file count, total characters / lines, average / median / max characters per file; heading levels (h1 / h2 / h3 and h4-h6), code fences, GFM table blocks, image references, link count; empty files, oversized files (`--max-chars`, default 200000), suspected drafts (missing final newline / trailing lone heading); `--lang` reports Chinese / English ratios and language guesses. Non-`.md` / `.markdown` files are ignored by default (`--all` includes them), and an empty directory returns normally.

When a chunking kernel (such as `scripts/chunking.py`) is found, `--chunk-preview` trial-chunks sampled files and reports average chunk characters / estimated tokens and the number of oversize chunks; if the kernel is absent it degrades gracefully and explains why.

After installing the package it is also available as `omni-md-toolkit corpus_stats --dir ./docs`.

## Markdown structure tools (toc / split / merge)

Lightweight structural tools for cleaned Markdown, pure standard library; each script runs standalone and as a sub-command:

```bash
# Generate a TOC (GitHub-style anchors, supports --depth / --prefix / --ordered)
python scripts/toc_md.py "long.md" -o toc.md
omni-md-toolkit toc "long.md" --depth 2 --ordered

# Split by heading (default h2, front matter to _front.md, --index generates an index, --overwrite to replace)
python scripts/split_md.py "long.md" --dir out --index
omni-md-toolkit split "long.md" --dir out --by h3

# Merge in order (blank-line separated, optional leading TOC and title line)
python scripts/merge_md.py a.md b.md -o merged.md
omni-md-toolkit merge a.md b.md --toc --title "Collection" -o merged.md
```

- `toc`: scans `#` / `##` / `###` (adjustable with `--depth`), anchors match GitHub rendering (keeps Chinese/letters/digits, drops spaces and punctuation, duplicate headings get `-1` appended).
- `split`: splits at the chosen heading level, file names come from the heading slug; `#` inside fenced code blocks and tables is not split; existing files are not overwritten by default.
- `merge`: concatenates files in the given order, blank-line separated; `--toc` reuses the TOC logic, `--title` emits a `# Title` with an intro line.
- Missing input files, empty files or parse failures print a clear error and exit with code `1`.

## Repository layout

```
omni-md-toolkit/
├── README.md / README.en.md
├── LICENSE / NOTICE.md      # MIT; third-party components and licenses
├── CHANGELOG.md             # release history (Keep a Changelog)
├── FAQ.md                   # frequently asked questions (ZH/EN)
├── ROADMAP.md               # direction for RAG document parsing and Markdown tooling
├── pyproject.toml           # PyPI packaging config (dependencies live here, requirements.txt kept in sync)
├── requirements.txt
├── 标题黑名单.txt             # persistent suppression list for false headings (one per line)
├── SKILL.md                 # workflow guide for AI assistants
├── docs/
│   ├── 版式自整理规范.md      # target layout + 34-rule gate table
│   ├── ARCHITECTURE.md      # architecture notes (bilingual, with mermaid diagrams)
│   ├── PERFORMANCE.md       # reproducible benchmark environment and results
│   └── demo.html            # offline browser demo page (.txt / .md / .csv)
├── examples/
│   └── rag_ingest.py        # RAG batch preprocessing example (manifest + heading-aware chunks)
├── benchmarks/
│   └── benchmark.py         # reproducible synthetic micro-benchmark
├── src/omni_md_toolkit/
│   ├── cli.py               # CLI entry: `omni-md-toolkit <sub-command>` (args and exit codes passed through)
│   ├── __main__.py          # `python -m omni_md_toolkit`
│   └── __init__.py
├── scripts/                 # standalone scripts, both sub-command implementations and runnable via `python scripts/xxx.py`
│   ├── convert.py            # single-file entry point (routing)
│   ├── pipeline.py           # folder-level batch pipeline
│   ├── md_reorganizer.py     # layout normalisation kernel
│   ├── md_lint.py            # 34-rule quality gate
│   ├── docx_merge_table.py   # Word merged-cell restoration
│   ├── docx_pptx_to_md.py    # PPT slides + speaker notes extraction
│   ├── doc_to_docx.py        # legacy .doc via Word COM to docx
│   ├── extract_text_pdf.py   # native multi-column text PDF extraction
│   ├── kindle_to_md.py       # native Kindle e-book unpacking
│   ├── ocr_llm.py            # two-pass scanned-page recognition (render + work sheet)
│   ├── ad_clean.py           # ad / watermark cleanup
│   ├── media_extract.py      # cross-format image extraction
│   ├── fix_tables.py         # post-hoc Markdown table repair
│   ├── search_md.py          # local Markdown full-text search (pure standard library)
│   └── llm_review.py         # semantic review work sheet (stage 2 entry)
└── tests/                   # pytest: CLI dispatch + docx/pptx/pdf/epub end-to-end + per-tool unit tests
```

## Field record

- **GB/T 1.1—2020 standard PDF**: multi-column clustering and numbered-heading levels extracted directly; when the table-of-contents font subset is broken, rebuilt from a real chapter whitelist.
- **21-slide PPTX**: all 21 speaker notes (~4000 characters) extracted on their slides, zero loss across body + notes.
- **Kindle e-book (azw3)**: gate result E0 / W0 / I0 with zero character multiset loss; chapters follow the OPF spine, not file-name order.
- **19 HR process documents**: mermaid diagrams converged to single A4-portrait graphs (up to 17 nodes, 12 levels deep).
- **One full delivery baseline**: Word reports with merged cells, 21-slide PPTX with notes, scanned e-books — all measured end to end as above.

Lessons learned (including code-level fixes) live in `docs/` and source comments; read the "measured" notes before changing code.

## Acknowledgements

This project stands on the shoulders of these open-source works:

- **[markitdown](https://github.com/microsoft/markitdown) (Microsoft, MIT License)** — generic format conversion engine for xlsx/xls/csv/html/msg/rtf/odt/txt/md (pandas falls back when markitdown lacks xlsx/csv); docx/pptx/legacy doc/PDF/e-books use this project's local engines, built as incremental improvements on its ideas.
- [PyMuPDF](https://pymupdf.readthedocs.io/) (Artifex, AGPL-3.0 / commercial dual-license) — scanned page rendering and PDF processing.
- [pdfplumber](https://github.com/jsvine/pdfplumber) (MIT) — text PDF parsing.
- [python-docx](https://github.com/python-openxml/python-docx) (MIT) / [python-pptx](https://github.com/scanny/python-pptx) (MIT) — Office file parsing.
- [pandas](https://pandas.pydata.org/) (BSD-3-Clause) / [openpyxl](https://openpyxl.readthedocs.io/) (MIT) / [tabulate](https://github.com/astanin/python-tabulate) (MIT) — table fallback and data output.
- [requests](https://github.com/psf/requests) (Apache-2.0) / [Pillow](https://python-pillow.org/) (HPND) — image fetching and processing.
- [beautifulsoup4](https://www.crummy.com/software/BeautifulSoup/) (MIT) / [lxml](https://lxml.de/) (BSD-3-Clause) — XHTML DOM rendering.
- `mobi` (see its PyPI page for the license) — Kindle e-book unpacking.
- `pywin32` (PSF-2.0, Windows only) — Word COM conversion for legacy `.doc`.

See [NOTICE.md](NOTICE.md) for the full license list.

## Online / offline browser demo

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

## RAG chunking (chunk)

The built-in pure-standard-library chunking kernel `omni_md_toolkit.chunking` splits Markdown straight into RAG-ready chunks (no tiktoken or other tokenizer dependency):

```bash
# JSONL output (one chunk per line); prints to stdout when -o is omitted
omni-md-toolkit chunk "report.md" -o chunks.jsonl
omni-md-toolkit chunk "report.md" -o chunks.jsonl --strategy heading --max-chars 2000 --overlap-chars 200
omni-md-toolkit chunk "report.md" -o chunks.jsonl --strategy token --max-tokens 400 --overlap-tokens 0
omni-md-toolkit chunk "report.md" -o chunks.jsonl --meta meta.json --source "report.md"

# Or run the standalone script / use it as a library
python scripts/chunk.py "report.md" -o chunks.jsonl --no-keep-tables --no-keep-code
```

```python
from omni_md_toolkit.chunking import chunk_markdown

chunks = chunk_markdown(text, strategy="heading", max_chars=2000, overlap_chars=200)
```

- **Strategies**: `heading` (default; splits at h2/h3 headings, then by characters when a section is too long), `chars` (character window + overlap), `token` (approximate token cap, approximation = `len(text)//4`).
- **Structure-safe boundaries**: never breaks inside a GFM table row, a fenced code block, or the middle of a list item; if a protected structure itself exceeds the limit it is kept whole and marked `oversize=true` (use `--no-keep-tables` / `--no-keep-code` to relax the corresponding protection).
- **JSONL fields**: `id` (sha256 prefix of `text + char_start`, stable and reproducible), `text`, `heading_path` (array of headings), `char_start`, `char_end` (half-open original offsets whose union covers the full text without gaps), `token_count`, `oversize`; `--source` adds `source`.
- **`--meta` statistics**: `chunk_count`, `total_chars`, `total_tokens`, `avg_tokens`, `oversize_count`, plus coverage checks `coverage` (`ok` / `starts_at_zero` / `ends_at_text_length` / `no_gaps` / `gaps` / `covered_chars` / `overlap_chars`) and `coverage_ok`, `coverage_contiguous`.
- Missing input files or invalid UTF-8 exit 1 with a clear error instead of a traceback.

## Corpus deduplication (dedupe)

RAG corpora often contain multiple copies of the same document (different directories / names / older edited versions). `dedupe` implements SimHash and MinHash in pure standard library and clusters near-duplicate Markdown by similarity; by default it is a **read-only dry run that never deletes files**:

```bash
python scripts/dedupe_md.py "docs" -r                              # recursive scan and print duplicate groups
python scripts/dedupe_md.py a.md b.md --json groups.json           # explicit files + JSON output
python scripts/dedupe_md.py "docs" -r --algo minhash --threshold 0.9   # switch to MinHash / tune threshold
python scripts/dedupe_md.py "docs" -r --delete --confirm           # dangerous: delete non-representative files
```

- Fingerprint kernel lives in `omni_md_toolkit.dedupe`: `simhash64(text, shingle=4, window=64)` (bit-weighted MD5 64-bit hashes of 4-gram shingles), `hamming` / `similarity`, and a 128-dimension MinHash; repeated fingerprints are identical for the same input.
- HTML tags / comments and code-block noise are stripped by default (`--keep-code` keeps code blocks in the fingerprint); binary or non-UTF-8 files are skipped.
- Default similarity threshold is `0.92` (`>=` groups together); each group lists the representative file, duplicate files and their similarity to the representative; review `groups.json` first, then clean up with `--delete --confirm`.

## Incremental ingestion (ingest)

Build a content manifest for a batch of Markdown, then only re-chunk or trigger callbacks for **new / changed** files instead of rerunning everything. Pure standard library, no extra dependencies:

```bash
# Default dry-run: print the diff "new X / changed Y / unchanged Z / deleted D", writes nothing
omni-md-toolkit ingest --dir "corpus" --recursive

# Write the manifest (default .ingest.json) and chunk new/changed files locally into --out (preserving relative paths)
omni-md-toolkit ingest --dir "corpus" --recursive --apply --chunk --out "out"

# Or run a custom callback; {file} is the placeholder for changed files
omni-md-toolkit ingest --dir "corpus" --recursive --apply --cmd "python chunk.py {file}"

# Machine-readable output
omni-md-toolkit ingest --dir "corpus" --json
```

The manifest records each `.md` file's relative path, `sha256`, `mtime` and size; change detection is based on `sha256`, and deleted files are dropped from the manifest automatically. A missing directory fails cleanly; a corrupt manifest is reported and rebuilt from an empty manifest. Without installing the package the equivalent is `python scripts/ingest_manifest.py --dir ...` (or `python scripts/ingest.py`).

## BM25 search (bm25)

Built-in BM25 keyword search with no third-party dependencies (pure standard library), ranking Markdown corpora by relevance and pairing with the chunking above for RAG recall. English is tokenized with lowercase `\w+`; Chinese defaults to character bigrams (no jieba needed), and `--tokenizer word` switches to whole-word tokenization.

```bash
# Recursive directory search (.md / .markdown), output rank / score / file:line / snippet
python scripts/bm25_search.py --dir ./docs --query "Chinese search keyword" --top 5

# Single file + structured JSON output
python scripts/bm25_search.py "a.md" --query "BM25 ranking" --json

# Persist an index and reuse it
python scripts/bm25_search.py --dir ./docs --index idx.json
python scripts/bm25_search.py --load idx.json --query "Chinese search"

# Equivalent sub-command form
omni-md-toolkit bm25 --dir ./docs --query "BM25" --top 10
```

Empty queries, no hits and empty directories return cleanly (exit 0, empty results); bad arguments or inputs exit 2.

## Contributing

Please [open an issue from a template](https://github.com/c990china/omni-md-toolkit/issues/new/choose) with a minimal reproducible file and the full output (redact private documents first). To work on the code: `pip install -e ".[dev]"`, then `pytest` (277 tests). See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) · Copyright (c) 2026 c990china. Third-party components keep their own licenses — see [NOTICE.md](NOTICE.md); PyMuPDF is AGPL-3.0 / commercial dual-licensed.
