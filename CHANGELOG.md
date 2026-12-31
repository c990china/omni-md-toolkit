# Changelog
# Changelog

## [1.4.1] - 2026-12-30

- Wave4 真 bug 修复：convert --stream 同文件保护（#31）、serve_http 去二次解码（#32）、redact/encoding_fix/md_rewrite/glossary_check 写回保留权限（#35/#45/#57/#67）、glossary 空 variant 校验（#67）、toc --insert --json 同时写回（#55）。
- Wave0-3 功能合并：bundle_export、属性/快照/fuzz 测试、pre-commit workflow、frontmatter、jsonl、统一配置、dir_tree、link_audit、fts_index、cmd_ref、feed_gen、wiki_graph、doc_contract。

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Added `examples/rag_ingest.py`, a standard-library batch ingestion example that converts a folder of documents to Markdown and writes a `manifest.jsonl` metadata sidecar (`source`, `output`, `title`, `char_count`, `plain_text_length`), with `--demo` for offline synthetic inputs and `--recursive` / `--no-gate` options.
- Added heading-aware chunking to `examples/rag_ingest.py`: `--chunks` emits `chunks.jsonl` with `text`, `heading_path`, `source`, `chunk_index` and `char_count` (default target `--max-chars 1200`). Headings inside fenced code are ignored, and an oversized code fence, table or paragraph is kept intact instead of being split mid-syntax.
- Added an offline browser demo (`docs/demo.html`) for `.txt` / `.md` / `.csv`: drag-and-drop or pick a file, preview the converted Markdown and download it. Processing stays in browser memory with no uploads and no external API calls.
- Added edge-case tests for zero-byte files, uppercase unsupported extensions, Chinese file names with spaces, pipe escaping in merged DOCX tables, empty XLSX sheets, empty/bullet-heavy DOCX and PPTX slides, textless PDF scan classification, untitled EPUB output naming, and RAG chunking boundaries.

### Fixed

- PPTX conversion now emits each paragraph inside one text frame separately with a blank line between paragraphs, so adjacent bullet points are no longer glued together by the layout normaliser (for example `要点一要点二`).

## [1.4.0] - 2026-12-23

### Added

- Packaged the project for PyPI as `omni-md-toolkit` (`pip install omni-md-toolkit`), with the `omni-md-toolkit` and `omdt` console entry points; requires Python 3.10+.
- Added a test suite of 47 tests and GitHub Actions CI (Windows and Ubuntu, Python 3.10 / 3.12 / 3.14).
- Added `CONTRIBUTING.md` plus issue and pull request templates.
- Added an English README (`README.en.md`), PyPI/CI/Python/license badges, and repository topics.

### Fixed

- `excel_merged` now preserves `colspan` when a merged range spans a single row.
- The CLI `--to` option now accepts `.markdown` output file names.
- The GUI no longer crashes when the output file name is empty.
- Fixed cross-drive path handling on Windows and `UnicodeDecodeError` on cp932-encoded (Shift_JIS) files.
- The GUI "stop" button now actually terminates the running conversion subprocess.
- Forced UTF-8 for stderr to avoid garbled output on Windows consoles.
- `md_reorganizer` no longer merges a parent heading that still has content; `md_lint` no longer false-positives on ebook title headings.

### Changed

- Adopted the MIT license, with third-party notices in `NOTICE.md`.

## [1.3.0] - 2026-10-12

### Added

- First public release: a single entry point that converts Word, Excel, PowerPoint, PDF (text and scanned), images, web pages, email, legacy `.doc`, and Kindle ebooks to Markdown, built on Microsoft's markitdown.
- Merged-cell restoration, PowerPoint speaker-notes extraction, a 34-rule lossless quality gate, and zero-OCR recognition of scanned PDFs.
