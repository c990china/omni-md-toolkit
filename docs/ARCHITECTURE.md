# 架构说明 / Architecture

> 本文档描述 omni-md-toolkit 当前已发布/已合并的架构（v1.4.0 + `CHANGELOG.md` 的 Unreleased 条目），不包含未实现的规划内容；路线图见 `ROADMAP.md`。

## 核心流程图 / Core flows

```mermaid
flowchart TD
    User["用户 / User"] --> Entry["三种等价入口 / Three entry points"]
    Entry --> CLI["omni-md-toolkit / python -m omni_md_toolkit"]
    Entry --> Direct["python scripts/convert.py 等独立脚本"]
    CLI -->|"runpy.run_path 参数与退出码透传"| Direct
    Direct --> Convert["convert.py 单文件入口"]
    Direct --> Pipeline["pipeline.py 批量流水线"]
    Direct --> Tools["md_reorganizer / md_lint / fix_tables / ad_clean / media_extract / llm_review"]
    Convert --> Classify{"格式判定 / classify"}
    Classify -->|".docx"| Docx["docx_merge_table 合并单元格还原"]
    Classify -->|".doc"| Doc["doc_to_docx Word COM"]
    Doc --> Docx
    Classify -->|".pptx"| Pptx["docx_pptx_to_md 备注与段落逐段输出"]
    Classify -->|"文本型 .pdf"| Pdf["extract_text_pdf 分栏聚类与标题定级"]
    Classify -->|"xlsx/xls/csv/html/msg/rtf/odt/txt/md"| Markit["markitdown 引擎 + pandas/bs4 降级"]
    Classify -->|"azw3/mobi/kf8/epub"| Kindle["kindle_to_md 原生解包与 spine 顺序"]
    Classify -->|"扫描型 PDF / 图片"| Scan["ocr_llm 渲染页面并打印作业单"]
    Scan -->|"退出码 3 等待当前视觉模型"| Pages["_pages/stem/page_NN_ocr.md"]
    Pages -->|"重跑同一命令自动合并"| Convert
    Docx --> MdRaw["原始 Markdown"]
    Pptx --> MdRaw
    Pdf --> MdRaw
    Markit --> MdRaw
    Kindle --> MdRaw
    MdRaw --> Reorg["md_reorganizer 版式自整理"]
    Reorg --> Ad["ad_clean 广告与水印清理"]
    Ad --> Gate["md_lint 34 条只读质量门禁"]
    Gate --> Deliver["唯一产物 stem.md"]
    Pipeline --> Convert
    Pipeline --> Reorg
    Pipeline --> Gate
    Gate --> Report["pipeline_report 汇总报告"]
```

```mermaid
sequenceDiagram
    participant U as 用户 / User
    participant C as convert.py
    participant V as 当前视觉模型 / Vision model client
    U->>C: convert scan.pdf
    C->>C: 渲染页面到 _pages/stem/ 并打印作业单
    C-->>U: 退出码 3 表示待接手
    U->>V: 按作业单逐页看图
    V-->>U: 写入 page_NN_ocr.md
    U->>C: 重跑 convert scan.pdf
    C->>C: 合并逐页稿 再自整理 再门禁
    C-->>U: 产出 stem.md
```

## 两段式交付与子命令分发 / Two-stage delivery and subcommand dispatch

交付统一分为两段：第一段由各转换引擎产出**原始提取**（不直接交付裸稿），第二段经过版式自整理、广告清理与只读门禁，产出**结构化 Markdown**（唯一产物 `stem.md`）。扫描件由当前视觉模型在两段之间补齐逐页 OCR 稿。
Delivery has two stages: conversion engines produce a **raw extraction** first (never delivered as-is), then layout normalisation, ad cleanup and the read-only gate produce the **structured Markdown** (the single deliverable `stem.md`). For scanned documents the current vision model fills in per-page OCR drafts between the two stages.

```mermaid
flowchart LR
    Src["原始文件 / Source file"] --> Raw["① 原始提取 / Raw extraction<br/>convert.py 调度各转换引擎<br/>docx / pptx / pdf / kindle / markitdown / 扫描件作业单"]
    Raw --> Struct["② 结构化 Markdown / Structured Markdown<br/>md_reorganizer → ad_clean → md_lint"]
    Struct --> Out["唯一产物 / Deliverable<br/>stem.md"]
```

三条等价入口最终都落到同一个「脚本 + `cli` 子命令分发」：`cli.py` 的 `COMMANDS` 表把子命令名映射到 `scripts/<子命令>.py`，用 `runpy.run_path` 透传参数与退出码；直接运行 `python scripts/<子命令>.py` 走同一份脚本。
All three equivalent entry points end at the same script + `cli` subcommand dispatch: `COMMANDS` in `cli.py` maps each subcommand to `scripts/<subcommand>.py` and forwards arguments and exit codes via `runpy.run_path`; running `python scripts/<subcommand>.py` directly executes the same script.

```mermaid
flowchart LR
    U["用户 / User"] --> A["omni-md-toolkit <子命令>"]
    U --> B["python -m omni_md_toolkit <子命令>"]
    U --> C["python scripts/<子命令>.py"]
    A --> CLI["cli.py · COMMANDS 子命令表"]
    B --> CLI
    CLI -->|"runpy.run_path 参数与退出码透传"| Script["scripts/<子命令>.py"]
    C --> Script
```

## 中文

### 1. 分层与职责

| 层 | 位置 | 职责 |
| --- | --- | --- |
| 打包与命令行入口 | `src/omni_md_toolkit/cli.py`、`__main__.py` | 定义 30 个子命令、定位 `scripts/`、`runpy` 透传参数与退出码、统一 UTF-8 标准输出/错误 |
| 独立脚本层 | `scripts/*.py` | 每个脚本既可独立运行，也可被其他脚本按同目录文件路径 `_load()` 加载；转换、整理、门禁、修复各自成模块 |
| 转换引擎 | `docx_merge_table.py`、`docx_pptx_to_md.py`、`doc_to_docx.py`、`extract_text_pdf.py`、`kindle_to_md.py`、`ocr_llm.py` | 按格式路由：Office 本地解析、文本 PDF 分栏抽取、电子书原生解包、扫描件渲染与作业单 |
| 后处理与门禁 | `md_reorganizer.py`、`ad_clean.py`、`md_lint.py` | 版式自整理、广告清理、34 条只读门禁（7 E + 23 W + 4 I）及可选字符级无损比对 |
| 批量编排 | `pipeline.py` | 扫描目录、逐文件调用 `convert.py --no-clean --no-gate`、统一执行一次整理/清理/门禁并输出汇总报告 |
| 语义核对入口 | `llm_review.py` | 打印「疑似缺失 / 表格问题 / 标题骨架 / 图片」四类作业单，供模型对照原文做第二段语义核对 |
| RAG 预处理示例 | `examples/rag_ingest.py` | 批量转 Markdown + `manifest.jsonl`；`--chunks` 按标题层级输出 `chunks.jsonl`（超长原子块整体保留） |
| 离线演示 | `docs/demo.html` | 纯浏览器内存处理 `.txt` / `.md` / `.csv`，预览与下载，不上传、不调用外部接口 |
| 测试与基准 | `tests/`、`benchmarks/benchmark.py` | 内存生成 docx/pptx/pdf/epub 端到端测试 + 边界用例；合成样例端到端微基准 |

### 2. 关键数据流

- **单文件**：`convert.py` 按扩展名与 PDF 字符/图片占比路由 → 转换引擎产出 Markdown（图片落盘到 `assets_<基名>/`）→ `md_reorganizer.full_reorganize()` → `ad_clean` → `md_lint` 门禁 → 写出唯一 `<基名>.md`。自整理失败或产物为空白时直接失败，不交付裸稿。
- **批量**：`pipeline.py` 收集支持的扩展名，逐个以 `--no-clean --no-gate` 调用 `convert.py`，再由流水线统一做一次版式整理、广告清理与门禁，失败项显式汇报并生成流水线报告；`--skip-exists` 支持断点续跑。
- **扫描件两段式**：第一次 `convert.py` 渲染页面并打印作业单，返回退出码 `3`；当前视觉模型逐页写 `_pages/<基名>/page_NN_ocr.md`；重跑同一命令合并、自整理、过门禁。已存在页稿自动跳过。
- **RAG 示例**：`rag_ingest.py` 对每个源文件调用 `convert.py`，写 `manifest.jsonl`；`--chunks` 时解析标题栈与原子块（代码围栏、表格、段落），输出 `chunks.jsonl`。

### 3. 设计约束

1. `scripts/` 的 30 个脚本保持独立脚本形态，不改成普通包内 import，也不移出 `scripts/`；安装时由打包配置随 wheel 带入。
2. 脚本统一用 `sys.stdout.reconfigure(encoding="utf-8")`，不替换 `sys.stdout`，避免被宿主回收时关闭底层缓冲。
3. 同一逻辑只保留一份实现：单文件与批量路径复用同一批库函数，避免两条链路漂移。
4. 产物必须已自整理，门禁独立只读；`md_lint` 不依赖组装阶段的中间状态自证。
5. 三种调用方式（命令、`python -m`、直接运行脚本）保持等价；新增脚本需同步登记到 `cli.COMMANDS`，测试会校验与 `tests/conftest.py` 的脚本清单一致。
6. `pyproject.toml` 与 `requirements.txt` 的依赖两处同步。

## English

### 1. Layers and responsibilities

| Layer | Location | Responsibility |
| --- | --- | --- |
| Packaging and CLI | `src/omni_md_toolkit/cli.py`, `__main__.py` | Defines the 30 subcommands, locates `scripts/`, forwards arguments and exit codes via `runpy`, and forces UTF-8 stdout/stderr |
| Standalone scripts | `scripts/*.py` | Each script runs directly and can also be loaded by sibling scripts via `_load()` by file path; conversion, normalisation, gating and repair stay separate modules |
| Conversion engines | `docx_merge_table.py`, `docx_pptx_to_md.py`, `doc_to_docx.py`, `extract_text_pdf.py`, `kindle_to_md.py`, `ocr_llm.py` | Format routing: local Office parsing, text-PDF column extraction, native e-book unpacking, scanned-page rendering and work sheets |
| Post-processing and gate | `md_reorganizer.py`, `ad_clean.py`, `md_lint.py` | Layout normalisation, ad cleanup, 34-rule read-only gate (7 E + 23 W + 4 I) with optional character-level loss comparison |
| Batch orchestration | `pipeline.py` | Scans a folder, calls `convert.py --no-clean --no-gate` per file, runs normalisation/cleanup/gate once in the pipeline, and writes a summary report |
| Semantic review entry | `llm_review.py` | Prints a work sheet for missing content, table issues, heading structure and images so the model can compare against the source |
| RAG ingestion example | `examples/rag_ingest.py` | Batch converts to Markdown plus `manifest.jsonl`; `--chunks` emits heading-aware `chunks.jsonl` while keeping oversized atomic blocks intact |
| Offline demo | `docs/demo.html` | Pure in-browser processing for `.txt` / `.md` / `.csv` with preview and download; no uploads or external APIs |
| Tests and benchmarks | `tests/`, `benchmarks/benchmark.py` | In-memory docx/pptx/pdf/epub end-to-end tests plus edge cases; synthetic end-to-end micro-benchmarks |

### 2. Key data flows

- **Single file:** `convert.py` routes by extension and PDF text/image ratio → conversion engine produces Markdown with images saved under `assets_<stem>/` → `md_reorganizer.full_reorganize()` → `ad_clean` → `md_lint` gate → one `<stem>.md` deliverable. A failed normalisation or an empty result is a hard failure; a raw draft is never delivered.
- **Batch:** `pipeline.py` collects supported files, calls `convert.py --no-clean --no-gate` for each, then performs one normalisation, ad cleanup and gate pass itself while writing a summary report; `--skip-exists` makes runs resumable.
- **Scanned two-pass:** The first `convert.py` run renders pages, prints a work sheet and exits `3`; the current vision model writes `_pages/<stem>/page_NN_ocr.md` per page; rerunning the same command merges, normalises and gates the result. Existing page drafts are skipped.
- **RAG example:** `rag_ingest.py` calls `convert.py` per source file and writes `manifest.jsonl`; with `--chunks`, it tracks the heading stack and atomic blocks (fenced code, tables, paragraphs) to emit `chunks.jsonl`.

### 3. Design invariants

1. The 30 scripts in `scripts/` stay standalone: they are not converted into regular imports or moved out of `scripts/`, and packaging includes them in the wheel.
2. Scripts use `sys.stdout.reconfigure(encoding="utf-8")` rather than replacing `sys.stdout`, so hosting/library reloads cannot close the underlying buffer.
3. One implementation per piece of logic: single-file and batch paths share the same library functions.
4. Delivered Markdown is always normalised, and `md_lint` remains read-only and never self-certifies from in-memory state.
5. The three invocation styles stay equivalent; any new script must be registered in `cli.COMMANDS`, and tests verify the list matches `tests/conftest.py`.
6. `pyproject.toml` and `requirements.txt` keep their dependency lists in sync.
