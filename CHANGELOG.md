# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
