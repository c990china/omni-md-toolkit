# 常见问题 / FAQ

本文档回答 omni-md-toolkit 的常见疑问。英文答案为简要对照，完整细节以源码注释、`README.md` / `README.en.md` 与各脚本 `--help` 为准。

## 1. 它和 markitdown 是什么关系？

通用格式（xlsx / xls / csv / html / msg / rtf / odt / txt / md 等）复用微软开源项目 [markitdown](https://github.com/microsoft/markitdown)（MIT）；针对 markitdown 处理不佳的场景，本项目提供本地增强引擎：DOCX 合并单元格还原、PPTX 演讲者备注与分段、文本型 PDF 分栏抽取、旧版 `.doc`（Windows + Word COM）、Kindle 电子书原生解包，以及扫描件的「渲染页面 → 当前模型看图写稿」两段式流程。  
**English:** markitdown handles generic formats; local engines cover merged DOCX cells, PPTX speaker notes/paragraphs, text-PDF column extraction, legacy `.doc` via Word COM, e-book unpacking, and the render-then-vision-model flow for scanned files.

## 2. 支持哪些格式？

- 文档：`.docx`、`.doc`（Windows + Word COM）
- 演示文稿：`.pptx`
- 表格/数据：`.xlsx`、`.xls`、`.csv`
- 网页/邮件/其他：`.html`、`.htm`、`.msg`、`.rtf`、`.odt`、`.txt`、`.md`
- PDF：文本型 `.pdf` 本地抽取；扫描型 `.pdf` / `.png` / `.jpg` / `.jpeg` / `.webp` 走看图写稿两段式
- 电子书：`.azw3`、`.mobi`、`.kf8`、`.epub`  
**English:** See the format table in `README.en.md`; the same routing is implemented in `scripts/convert.py` and `scripts/pipeline.py`.

## 3. 如何安装？支持哪些 Python 版本？

需要 Python 3.10 – 3.14（与 markitdown 的要求一致）：

```bash
pip install omni-md-toolkit                 # 提供 omni-md-toolkit 与短别名 omdt
uv tool install --prerelease allow omni-md-toolkit   # uv 需显式放行预发布依赖
```

从源码开发：`pip install -e ".[dev]"`。  
**English:** Python 3.10–3.14; use `pip install omni-md-toolkit`, or `uv tool install --prerelease allow omni-md-toolkit`.

## 4. `omni-md-toolkit <子命令>`、`python -m omni_md_toolkit <子命令>`、`python scripts/<脚本>.py` 有什么区别？

三者等价：命令行入口只负责把子命令映射到 `scripts/` 下对应脚本，参数与退出码原样透传。`omni-md-toolkit list` 会列出全部 14 个子命令；未安装包时可克隆仓库并 `pip install -r requirements.txt`，然后直接运行 `python scripts/<子命令>.py`。  
**English:** All three invocation styles are equivalent and forward arguments/exit codes unchanged; `omni-md-toolkit list` shows all 14 commands.

## 5. 为什么每个源文件只产出一个 `<基名>.md`？

`convert.py` / `pipeline.py` 的交付契约：产物只有与源文件同名的 `<基名>.md`，且已通过版式自整理；自整理失败时宁可报错/摘除产物，也不会把未整理的裸稿当成品交付。整理链路在完整流水线中只运行一次，避免重复整理导致振荡。  
**English:** One deliverable `<name>.md` per source, already normalised; a failed normalisation step never falls back to a raw draft.

## 6. 扫描件 PDF / 图片为什么需要两步？会调用 OCR 或外部网关吗？

不做 OCR，也不调用任何外部 OCR 网关或密钥。第 1 步 `convert.py` 只把页面渲染到 `_pages/<基名>/page_NN.png` 并打印作业单，此时退出码为 **3**（表示待当前模型接手，不是失败）；由当前视觉模型逐页看图写 `page_NN_ocr.md` 后，第 2 步重跑同一命令即自动合并、整理、门禁。已存在的逐页稿会自动跳过，支持断点续跑。没有视觉能力时，客户端应切换到支持看图的模型。  
**English:** No OCR service or API key. Pass 1 renders pages and exits `3` with a work sheet; the current vision model writes `_pages/<name>/page_NN_ocr.md`; pass 2 reruns the same command to merge and normalise.

## 7. 电子书为什么不走 markitdown？装饰小图会保留吗？

markitdown 的 epub 分支依赖可选依赖 `ebooklib`，缺失时可能静默退化为 zip 文件清单、正文丢失，因此 `.azw3` / `.mobi` / `.kf8` / `.epub` 统一走本地 `kindle_to_md.py`：按 `content.opf` 的 spine 顺序还原章节（不按文件名字典序），图片落盘到 `assets_<基名>/` 并使用相对路径。章首装饰小图默认剔除，需要保留时加 `--keep-decor`。  
**English:** E-books use the local unpack engine to avoid markitdown's silent epub fallback; chapters follow the OPF spine, images are saved beside the output, and decorative thumbnails are dropped unless `--keep-decor` is passed.

## 8. Word 合并单元格怎么还原？有什么风险？

`docx_merge_table.py` 直接遍历 OOXML 的 `w:gridSpan` / `w:vMerge`，还原真实跨行跨列并输出带分隔行的标准 Markdown 表格。脚本对「相邻且内容完全相同的单元格」采用启发式折叠，统计类表格建议转换后抽样核对，必要时用 `md_lint.py --source 源.docx` 做字符级无损比对。  
**English:** `docx_merge_table.py` walks OOXML `gridSpan` / `vMerge` directly; folding adjacent identical cells is heuristic, so spot-check statistics tables and use `md_lint --source` for loss checking.

## 9. PPTX 的演讲者备注和同一文本框里的多个要点会丢吗？

备注按页抽取为引用块，与幻灯片正文区分；同一文本框内的各段落（列表项）逐段输出、段间空一行，避免整理器把相邻要点粘连成一段（例如「要点一要点二」）。  
**English:** Speaker notes are extracted per slide as blockquotes; paragraphs inside one text frame are emitted separately with blank lines so bullets are not glued together.

## 10. 旧版 `.doc` 需要什么条件？

需要 Windows 且本机安装 Microsoft Word（通过 Word COM 转成 `.docx`），随后走 DOCX 合并单元格修复链路。非 Windows 或无 Word 的环境请先自行转为 `.docx`。  
**English:** Legacy `.doc` conversion requires Windows with Microsoft Word installed (Word COM); otherwise convert to `.docx` first.

## 11. 质量门禁有多少条规则？返回码是什么含义？

`md_lint.py` 只读体检，共 34 条规则：7 条 E 级阻断、23 条 W 级警告、4 条 I 级提示（完整表见 `docs/版式自整理规范.md`）。`md_lint` 返回码：`0` 通过、`1` 存在 E 级问题、`2` 仅 W 级问题且设置了 `--fail-on warning`、`3` 运行错误。`convert.py` 返回码：`0` 成功、`1` 失败或门禁拦截、`2` 不支持的扩展名/参数错误、`3` 扫描件等待视觉模型接手。  
**English:** 34 rules (7 E / 23 W / 4 I), read-only. `md_lint`: 0 pass, 1 E-level, 2 W-level under `--fail-on warning`, 3 runtime error. `convert.py`: 0 success, 1 failure/gate block, 2 unsupported input, 3 waiting for the vision model.

## 12. 为什么还要 `llm_review.py`？整理器和模型谁先谁后？

`md_lint.py` 只检查格式、结构与字符级无损，不能判断「该有的标题/图片/语义是否真的齐全」。两段式交付：第一段脚本管版式（确定、免费、可复现），第二段由 `llm_review.py` 打印「疑似缺失 / 表格问题 / 标题骨架 / 图片」作业单，供当前模型对照原文核对。顺序不能反：模型改完后不要再跑整理器，只用 `md_lint.py` 复检。  
**English:** The gate checks format and loss, not semantic completeness. Run deterministic normalisation first, then use `llm_review.py`'s work sheet in the model stage; after model edits, only re-run `md_lint.py`.

## 13. 误把正文短句提升成标题怎么办？

维护 `标题黑名单.txt`（仓库根目录）或通过环境变量 `TITLE_BLACKLIST` 指定清单文件，每行一条；整理器会持续压制这些文本，登记一次对后续重跑生效。  
**English:** Add the line to `标题黑名单.txt` (or point `TITLE_BLACKLIST` at your own list); the normaliser suppresses it on later runs.

## 14. 离线演示页支持什么？会上传文件吗？

打开 `docs/demo.html` 即可在浏览器本地拖放或选择 `.txt` / `.md` / `.csv`，即时预览转换结果并下载。处理全部在浏览器内存中完成，不上传文件、不调用外部接口；DOCX / PPTX / PDF / EPUB 等请使用 Python CLI。  
**English:** `docs/demo.html` handles `.txt` / `.md` / `.csv` entirely in browser memory with preview and download; no uploads or external APIs.

## 15. RAG 预处理示例怎么用？`manifest.jsonl` 与 `chunks.jsonl` 有哪些字段？

见 `examples/rag_ingest.py`（仅依赖标准库与本包）：

```bash
python examples/rag_ingest.py --demo -o ./rag_demo_out
python examples/rag_ingest.py ./docs -o ./rag_out --recursive --chunks --max-chars 1200
```

- `manifest.jsonl` 每行一条元数据：`source`、`output`、`title`、`char_count`、`plain_text_length`。
- `chunks.jsonl`（加 `--chunks`）每行一个按标题层级切分的块：`text`、`heading_path`、`source`、`chunk_index`、`char_count`。目标块长不超过 `--max-chars`（默认 1200），但单个代码块、表格或段落本身超长时整体保留，不从中间切断；代码围栏内的 `#` 不会被当作标题。
- 无 H1 的表格类文件（如 CSV）可用 `--no-gate` 跳过门禁；`--demo` 已默认跳过门禁。  
**English:** `manifest.jsonl` has `source`, `output`, `title`, `char_count`, `plain_text_length`; optional `chunks.jsonl` adds `text`, `heading_path`, `source`, `chunk_index`, `char_count` with heading-aware packing and atomic oversized code fences/tables/paragraphs.

## 16. 怎么运行测试、静态检查与基准？

```bash
pip install -e ".[dev]"
pytest
ruff check src scripts tests
python benchmarks/benchmark.py --runs 3
```

CI 在 Windows 与 Ubuntu、Python 3.10 / 3.12 / 3.14 上运行 ruff 与 pytest。当前测试数量与 CI 状态以 `README.md` / GitHub Actions 为准；基准环境与实测结果见 `docs/PERFORMANCE.md`。  
**English:** `pip install -e ".[dev]"`, then `pytest`, `ruff check src scripts tests`, and `python benchmarks/benchmark.py`; CI covers Windows/Ubuntu with Python 3.10/3.12/3.14. See `docs/PERFORMANCE.md` for benchmark results and `CONTRIBUTING.md` for conventions.

## 17. 转换会把文档上传到云端吗？

文本转换、整理、门禁、电子书解包、RAG 示例与离线演示页都在本机运行，不调用外部网络服务；扫描件流程只在本机渲染页面，页面图片由「当前视觉模型」读取并写稿——若你使用的模型客户端本身是云端服务，是否上传由该客户端决定，涉密文档请先脱敏或改用本地模型。  
**English:** Local conversion, normalisation, gating, e-books, RAG example and demo stay on your machine. Scanned pages are read by whichever vision-model client you use; if that client is cloud-hosted, redact sensitive files first.
