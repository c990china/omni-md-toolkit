# omni-md-toolkit · 全能通用 Markdown 转换工具包

[![CI](https://github.com/c990china/omni-md-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/c990china/omni-md-toolkit/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%E2%80%93%203.14-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/omni-md-toolkit)](https://pypi.org/project/omni-md-toolkit/)
**把任意文档一键转成干净、合规、可人工审阅的 Markdown。**

[English](README.en.md) · [贡献指南 / Contributing](CONTRIBUTING.md) · [FAQ](FAQ.md) · [架构 / Architecture](docs/ARCHITECTURE.md) · [性能 / Performance](docs/PERFORMANCE.md) · [路线图 / Roadmap](ROADMAP.md) · [更新日志 / Changelog](CHANGELOG.md)

Word / Excel / PPT / PDF（文本型 + 扫描型）/ 图片 / 网页 / 邮件 / 旧版 `.doc` / **Kindle 电子书（azw3 / mobi / kf8 / epub）**——丢给它，产出排版工整、表格无损、图片规范落盘的同名 `.md`。

> 本项目的通用格式转换引擎基于微软开源的 [markitdown](https://github.com/microsoft/markitdown)（MIT），
> 并针对中文场景重写了大量本地增强逻辑（见下方「致谢」）。

---

## 它解决什么问题

市面上的转换工具各有各的坑，本工具包一次性把这些坑都踩完并修好了：

| 痛点 | 本工具包的做法 |
|---|---|
| Word 合并单元格被展平错位 | `gridSpan` / `vMerge` 跨行跨列**精准还原**，不是拍平成网格 |
| 旧版 `.doc` 没人管 | Windows + Word COM 自动转 `.docx` 再走修复链路 |
| PPT 转完只剩正文、**备注丢了** | 演讲者备注**同页抽取**，以引用块输出（备注即内容，缺备注＝丢稿） |
| 中文排版稀烂 | 内置 41 条规则的版式自整理 + 无损质量门禁 |
| 扫描件 PDF 要配 OCR 密钥 | **不做 OCR、不调网关**：脚本渲染页面，由当前大模型自己看图写稿 |
| markitdown 的 epub 分支会静默丢正文 | Kindle 电子书走**本地原生解包引擎**（实测修复「16 章正文全丢、仅剩文件清单」） |

---

## 支持格式

| 类别 | 格式 | 引擎 |
|---|---|---|
| 文档 | `.docx` | 本地增强引擎（合并单元格精准还原 + 图片落盘） |
| 文档 | `.doc`（Word 97-2003） | Word COM 转 docx → 走 docx 链路 |
| 演示 | `.pptx` | 本地引擎（形状排序 + 演讲者备注同页抽取 + 图片落盘） |
| 表格/数据 | `.xlsx` `.xls` `.csv` | markitdown 引擎（pandas 优雅降级） |
| 网页/邮件/其他 | `.html` `.msg` `.rtf` `.odt` `.txt` `.md` | markitdown 引擎 / 本地直读 |
| PDF | 文本型 `.pdf` | 本地原生分栏聚类抽取（多栏、编号标题定级、CID 清洗） |
| PDF | 扫描型 `.pdf` / 纯图片 | 渲染页面 → 当前模型看图写稿（**零 OCR、零密钥**） |
| 电子书 | `.azw3` `.mobi` `.kf8` `.epub` | 本地原生解包 + XHTML DOM 抽取 |

### 支持的输入格式（补充）

以下脚本均为独立可跑（`python scripts/<脚本>.py`），并已在 `omni-md-toolkit` 注册同名子命令；纯标准库实现（YAML 可选依赖 pyyaml）。

| 格式 | 脚本 / 子命令 | 说明与用法 |
|---|---|---|
| `.eml` 邮件 | `eml_to_md` | 邮件头 + 正文（纯文本优先，HTML 转 MD）+ 附件清单；`eml_to_md <in.eml> [-o out.md] [--save-attachments DIR]` |
| `.srt` / `.vtt` 字幕 | `subtitle_to_md` | 带时间戳清单，或 `--merge-gap 1.5` 合并成段落；`subtitle_to_md <in.srt\|vtt> [-o out.md] [--merge-gap 1.5]` |
| `.ipynb` Notebook | `ipynb_to_md` | markdown cell 原样 + 代码块；`--with-outputs` 保留纯文本输出，`--extract-images DIR` 图片落盘；`ipynb_to_md <in.ipynb> [-o out.md] [--with-outputs]` |
| `.json` / `.xml` / `.yaml` | `structured_to_md` | 对象转键值/标题树，对象数组转 GFM 表格；`structured_to_md <in.json\|xml\|yaml> [-o out.md]` |

---

## 安装

需要 Python 3.10 – 3.14（随 [markitdown](https://github.com/microsoft/markitdown) 的要求）。

```bash
# pip（推荐）：装完即有 omni-md-toolkit 命令（短别名 omdt）
pip install omni-md-toolkit

# 从源码安装
pip install "git+https://github.com/c990china/omni-md-toolkit.git"

# uv：markitdown[all] 依赖一个预发布版的 azure-ai-contentunderstanding，
#    uv 默认不放行预发布，必须显式加 --prerelease allow（pip 会自动放行）
uv tool install --prerelease allow omni-md-toolkit

# 只装依赖、不装包（保留 `python scripts/xxx.py` 的用法，适合让 AI 助手按 SKILL.md 走全流程）
git clone https://github.com/c990china/omni-md-toolkit.git
pip install -r requirements.txt
```

安装后用 `omni-md-toolkit <子命令>`（或 `python -m omni_md_toolkit`），子命令就是各脚本的名字，
参数原样透传；不装包时把 `omni-md-toolkit <子命令>` 换成 `python scripts/<子命令>.py` 即可，两者等价。
`omni-md-toolkit list` 列出全部 35 个子命令，`omni-md-toolkit <子命令> --help` 查看其参数。

---

## 快速开始

```bash
# 1) 单文件转换：产出与源文件同名的 <基名>.md
omni-md-toolkit convert "工作报告.docx"

# 2) 批量转换整个文件夹（自动整理 + 门禁体检）
omni-md-toolkit pipeline "D:\待处理文档"
omni-md-toolkit pipeline "D:\待处理文档" --skip-exists   # 断点续跑
```

未安装包时写成 `python scripts/convert.py "工作报告.docx"`、`python scripts/pipeline.py "D:\待处理文档"`，效果相同。

转换链路全自动：**内容转换 → 图片反解落盘 → 版式自整理 → 广告水印清理 → 41 条质量门禁**。
任何一步失败都会明确报错，**绝不把没整理的半成品当成品交付**。

### 扫描件 / 图片：两步走

```bash
omni-md-toolkit convert "扫描件.pdf"     # 第 1 步：渲染页面 + 打印作业单（退出码 3 = 待接手，不是失败）
# 按照作业单，由当前大模型逐页看图，把内容写进 _pages/<基名>/page_NN_ocr.md
omni-md-toolkit convert "扫描件.pdf"     # 第 2 步：重跑即自动合并 + 整理 + 门禁
```

支持断点续跑：已存在的逐页稿自动跳过，中断后随时继续。

---

## 核心设计：两段式交付

**第一段（脚本，确定、免费、可复现）** 管版式：合并断行、定标题层级、去页眉页脚、压空行。
**第二段（大模型，需要判断）** 管语义：拿原文对照，补回真丢的内容、按原文重建表格、修假标题。

```bash
# 第一段完成后，打印「四类待核对项」作业单（疑似缺失 / 表格问题 / 标题骨架 / 图片）
python scripts/llm_review.py "源文件.docx"
```

顺序不能反：模型在乱稿上改完，随后那次整理会把刚改对的东西又推翻一遍。

---

## 实用小工具

```bash
python scripts/md_reorganizer.py "a.md"        # 版式自整理（幂等，全链路只跑一次）
python scripts/md_lint.py "a.md" --source "源.docx"   # 41 条规则门禁：9 E + 26 W + 6 I；--strict 任一 W 即失败
python scripts/fix_tables.py "a.md"            # 已转好的 MD 表格坏了？就地修复（默认预览，--apply 落盘）
python scripts/docx_pptx_to_md.py pptx "slides.pptx"   # PPT 逐页 + 演讲者备注同页抽取
python scripts/media_extract.py image "图目录" --alt-file "alt.txt"   # 图片批量抽离 + alt 作业单
python scripts/ad_clean.py "a.md" --ad-image   # 广告水印清理（图片广告由当前模型看图判断）
```

### 反向转换（md → HTML / DOCX）

除了「任意格式 → md」，也可以把整理好的 Markdown 再导出成可分发的 HTML / Word，形成闭环：

```bash
# Markdown → 自包含单文件 HTML（自动目录、响应式样式、中文字体友好；纯标准库）
python scripts/md2html.py "报告.md"                        # 生成 报告.html
python scripts/md2html.py "报告.md" -o "out.html" --title "季度报告"
python scripts/md2html.py "报告.md" --no-toc --embed-images --css extra.css

# Markdown → Word (.docx)（标题样式、表格、代码块、引用、图片；基于 python-docx）
python scripts/md2docx.py "报告.md"                        # 生成 报告.docx
python scripts/md2docx.py "报告.md" -o "out.docx" --font "微软雅黑"
```

不装包时直接 `python scripts/md2html.py` / `python scripts/md2docx.py`；装包后等价于
`omni-md-toolkit md2html` / `omni-md-toolkit md2docx`。`--embed-images` 会把本地图片内联为
base64 data URI，导出单个 HTML 即可分发；输入不存在、空文件或非法 UTF-8 时均以中文提示报错并返回退出码 1。

`标题黑名单.txt` 是**用户可维护的例外清单**：整理器靠启发式猜标题，总有几句正文短句被误升成标题——把它们登记进去，下次重跑就不再误判（比每次手工改产物更彻底）。

### PDF 抽取（extract_text_pdf.py）

文本型 PDF 直取文字层，默认输出到 stdout，`-o` 落盘：

```bash
python scripts/extract_text_pdf.py "报告.pdf" -o "报告.md"
python scripts/extract_text_pdf.py "报告.pdf" --pages 1-3,7 --json
```

- `--tables` / `--no-tables`：用 PyMuPDF `find_tables()` 输出 GFM 表格（默认开启）；接口不可用时回退为按列对齐的纯文本表。
- `--layout` / `--single-column`：默认自动按 x 坐标聚类检测双栏，按「左栏→右栏」输出；`--single-column` 强制单栏顺序。
- `--pages 1-3,7`：页码范围，支持单页、开放区间 `2-` / `-3`，越界给干净报错。
- `--min-chars N`：页面文本字符数低于阈值（默认 20）时标 `<!-- 可能为扫描件 -->`，并在 stderr 汇总提示改用 `ocr_llm.py` 配 OCR。
- `--json`：输出 `{"pages":[{"page","text","tables","is_scan"}]}`。
- 加密、零页、空文件、损坏 PDF 均输出干净错误提示并返回非零退出码。

---

## 开发体验与分发

### 环境自检 doctor

装完先跑一次自检，确认 Python 版本（3.10–3.14）、关键依赖（markitdown / python-docx / python-pptx / PyMuPDF / pandas / openpyxl / bs4 / lxml / mobi）、markitdown 版本、Windows Word COM 与当前目录可写性：

```bash
omni-md-toolkit doctor
omni-md-toolkit doctor --json    # 结构化结果，便于 CI 或脚本判断
```

输出 PASS / WARN / FAIL 表格并附修复命令；有 FAIL 退出码 1，仅 WARN 退出码 0。

Shell 补全可直接生成（枚举全部子命令，无副作用）：

```bash
omni-md-toolkit completion bash >> ~/.bashrc
omni-md-toolkit completion zsh > ~/.zfunc/_omni-md-toolkit
omni-md-toolkit completion powershell | Out-File -Append $PROFILE
```

### 脚本化调用（--json）

`convert` 与 `pipeline` 加 `--json` 后，**stdout 只输出一行 JSON**，人类可读日志全部走 stderr，默认人类输出不变：

```bash
omni-md-toolkit convert "报告.docx" --json
omni-md-toolkit pipeline "./待处理文档" --out ./out --json
```

JSON 摘要包含输入、输出 `.md` 路径、退出码与含义、耗时、门禁是否通过、错误信息（pipeline 还含逐文件报告与统计）。退出码语义保持：0 成功 / 1 失败 / 2 待模型接手 / 3 门禁不可信。

### 并发批处理（--jobs）

`pipeline` 默认单线程；`--jobs N` 用线程池并发转换多个文件，报告与 JSON 汇总顺序仍与单线程一致，失败项线程安全收集：

```bash
omni-md-toolkit pipeline "./待处理文档" --jobs 4
omni-md-toolkit pipeline "./待处理文档" --jobs 4 --fail-fast   # 遇到首个失败即停止
```

### Docker

仓库提供 `Dockerfile`（`python:3.12-slim`，非 root 运行，入口为 `omni-md-toolkit`）与 `.dockerignore`：

```bash
docker build -t omni-md-toolkit .
docker run --rm -v "${PWD}:/work" omni-md-toolkit convert "报告.docx"
docker run --rm -v "${PWD}:/work" omni-md-toolkit doctor
```

挂载目录需对容器内非 root 用户可写（Linux 下可加 `--user "$(id -u):$(id -g)"`）。

### GitHub Actions 中调用

在 workflow 里安装后直接作为命令行或 python 模块调用：

```yaml
- uses: actions/setup-python@v7
  with:
    python-version: "3.12"
- run: python -m pip install omni-md-toolkit
- run: omni-md-toolkit doctor --json
- run: omni-md-toolkit pipeline ./docs --out ./md_out --jobs 2 --json
```

---
## 本地全文检索（search）

对已转成 Markdown 的语料做本地全文查找，纯标准库实现，不依赖外部搜索引擎，适合 RAG 预处理与人工校对：

```bash
python scripts/search_md.py --dir "语料目录" --recursive "关键词"        # 大小写不敏感子串
python scripts/search_md.py --dir "语料目录" -r --case "TODO"           # 区分大小写
python scripts/search_md.py --dir "语料目录" -r --regex "第[0-9]+章"     # 正则（re.search）
python scripts/search_md.py --dir "语料目录" -r --word "API"            # 整词匹配
python scripts/search_md.py a.md b.md "关键词" --json --max-results 20  # 指定文件列表，结构化输出
python scripts/search_md.py --dir "语料目录" -r "关键词" --count         # 只统计命中数
python scripts/search_md.py --dir "语料目录" -r "关键词" --files         # 只列命中文件
```

- 输出默认为每命中一行 `文件:行号: 行文本`；`--json` 输出 `{file, line_no, line, text}` 数组。
- `--snippet N` 每文件最多显示 N 条，`--max-results N` 全局上限。
- 自动跳过二进制文件与超过 `--max-file`（默认 5MB）的大文件；UTF-8 解码容错。
- 无命中退出码 0 并打印「未找到」；目录不存在 / 正则无效退出码 1 并给出清晰报错。
- 也注册为子命令：`omni-md-toolkit search_md --dir "语料目录" -r "关键词"`。
## 语料统计（corpus_stats）

给一个 Markdown 语料目录做总览统计，帮助判断语料规模与质量、指导分块参数（纯标准库、只读扫描，绝不修改文件）：

```bash
python scripts/corpus_stats.py --dir ./docs                     # 人类可读总览表
python scripts/corpus_stats.py --dir ./docs --recursive --json  # 递归子目录 + 结构化 JSON
python scripts/corpus_stats.py a.md b.md --lang                 # 文件列表 + 中英文占比
python scripts/corpus_stats.py --dir ./docs --csv stats.csv     # 导出逐文件明细 CSV
python scripts/corpus_stats.py --dir ./docs --chunk-preview --chunk-max-chars 1200
```

统计内容：文件数、总字符 / 总行数、平均 / 中位 / 最大单文件字符；标题层级（h1 / h2 / h3 及 h4-h6）、代码围栏、GFM 表格块、图片引用、链接数；空文件、超长单文件（`--max-chars`，默认 200000）、疑似半成品（缺尾换行 / 末尾孤标题）；`--lang` 输出中文 / 英文占比与语言猜测。非 `.md` / `.markdown` 文件默认忽略（`--all` 才计入），空目录也能正常返回。

`--chunk-preview` 在发现分块内核（如 `scripts/chunking.py`）时对抽样文件试分块，报告平均块字符 / 估算 token 与 oversize 块数；内核不存在时优雅降级并说明原因。

安装包后同样可用 `omni-md-toolkit corpus_stats --dir ./docs`。
## md 整理工具（toc / split / merge）

给整理好的 Markdown 提供轻量结构化工具，纯标准库实现，每个脚本既可独立运行也可作为子命令调用：

```bash
# 生成目录（GitHub 风格锚点，支持 --depth / --prefix / --ordered）
python scripts/toc_md.py "长文.md" -o toc.md
omni-md-toolkit toc "长文.md" --depth 2 --ordered

# 按标题拆分（默认 h2，前置内容写入 _front.md，--index 生成目录，--overwrite 才覆盖）
python scripts/split_md.py "长文.md" --dir out --index
omni-md-toolkit split "长文.md" --dir out --by h3

# 按顺序合并（空行分隔，可选前置目录与标题说明行）
python scripts/merge_md.py a.md b.md -o merged.md
omni-md-toolkit merge a.md b.md --toc --title "合集" -o merged.md
```

- `toc`：扫描 `#` / `##` / `###`（可用 `--depth` 调整），锚点与 GitHub 渲染一致（保留中文/字母/数字，去空格与标点，重复标题自动追加 `-1`）。
- `split`：按指定标题级别拆分，文件名取标题 slug；围栏代码块与表格里的 `#` 不会误切；已存在文件默认不覆盖。
- `merge`：按给定顺序拼接多个文件，块间空行分隔；`--toc` 复用目录逻辑，`--title` 生成 `# 标题` 与说明行。
- 输入文件不存在、为空或解析失败时输出中文错误并以退出码 `1` 结束。
## 表格与元数据

把 Markdown 里的 GFM 表格抽成结构化数据、把文档元数据抽出来，供 RAG 引用与二次加工（纯标准库，无需额外依赖）：

```bash
# 表格抽取：默认 JSON（每表含 index / headers / align / rows）
python scripts/table_extract.py "a.md" --json
python scripts/table_extract.py "a.md" --json -o tables.json
python scripts/table_extract.py "a.md" --index 2 --min-rows 3    # 只抽第 2 个表，过滤过短表

# 表格转 CSV：多表每表一个 CSV（-o 为目录），--merge 合并到同一文件
python scripts/table_extract.py "a.md" --csv -o ./csvs
python scripts/table_extract.py "a.md" --csv --merge -o all.csv

# 文档元数据：标题 / 作者 / 日期 / 关键词 / 语言（中文占比）
python scripts/meta_extract.py "a.md"                 # 预览键值摘要
python scripts/meta_extract.py "a.md" --frontmatter   # 输出 YAML frontmatter
python scripts/meta_extract.py "a.md" --json          # 输出 JSON
python scripts/meta_extract.py "a.md" --apply         # 把 frontmatter 写回文件头（重复执行不叠加）
```

- 表格抽取忽略围栏代码块里的伪表格，正确处理单元格内转义管道 `\|` 与对齐行 `:---:`；`--index` 为 1 起始。
- 元数据启发式口径：标题取首个 H1（跳过代码围栏），否则用文件名主干；作者/日期支持已有 frontmatter 与正文常见模式（日期统一为 `YYYY-MM-DD`，文件名日期也会识别）；关键词取标题分词 + 正文高频词 Top-K；语言按中文字符占比判定（`zh` / `en` / `unknown`）。
- 子命令等价写法：`omni-md-toolkit table_extract …` 与 `omni-md-toolkit meta_extract …`。

---

## 目录结构

```
omni-md-toolkit/
├── README.md / README.en.md
├── LICENSE / NOTICE.md      # MIT；第三方组件与许可清单
├── CHANGELOG.md             # 版本变更记录（Keep a Changelog）
├── FAQ.md                   # 常见问题（中英对照）
├── ROADMAP.md               # 面向 RAG 文档解析与 Markdown 工具的方向
├── pyproject.toml           # PyPI 打包配置（依赖以这里为准，requirements.txt 与之保持一致）
├── requirements.txt
├── 标题黑名单.txt             # 标题误判的可持续压制入口（每行一条）
├── SKILL.md                 # 给 AI 助手用的流程说明
├── docs/
│   ├── 版式自整理规范.md      # 排版目标态 + 41 条门禁规则表
│   ├── ARCHITECTURE.md      # 架构说明（中英双语，含 mermaid 流程图）
│   ├── PERFORMANCE.md       # 可复现基准环境与实测结果
│   └── demo.html            # 离线浏览器演示页（.txt / .md / .csv）
├── examples/
│   └── rag_ingest.py        # RAG 批量预处理示例（manifest + 标题感知分块）
├── benchmarks/
│   └── benchmark.py         # 合成样例可复现微基准
├── src/omni_md_toolkit/
│   ├── cli.py               # 命令行入口：`omni-md-toolkit <子命令>`（参数透传、退出码透传）
│   ├── __main__.py          # `python -m omni_md_toolkit`
│   └── __init__.py
├── scripts/                 # 39 个独立脚本，既是子命令的实现，也可 `python scripts/xxx.py` 直接运行
│   ├── convert.py            # 单文件统一入口（路由派发）
│   ├── pipeline.py           # 目录级批量一键流水线
│   ├── md_reorganizer.py     # 版式自整理内核
│   ├── md_lint.py            # 41 条质量门禁
│   ├── doc_contract.py       # 契约驱动的文档合规检查（--strict 门禁）
│   ├── docx_merge_table.py   # Word 合并单元格精准还原
│   ├── docx_pptx_to_md.py    # PPT 逐页 + 演讲者备注抽取
│   ├── doc_to_docx.py        # 旧版 .doc 经 Word COM 转 docx
│   ├── extract_text_pdf.py   # 文本型 PDF 原生分栏抽取
│   ├── kindle_to_md.py       # Kindle 电子书原生解包抽取
│   ├── ocr_llm.py            # 扫描件两段式直识（渲染 + 作业单）
│   ├── ad_clean.py           # 广告水印清理
│   ├── media_extract.py      # 跨格式图片抽离落盘
│   ├── fix_tables.py         # MD 表格事后修复
│   ├── search_md.py          # 本地 Markdown 全文检索（纯标准库）
│   └── llm_review.py         # 语义核对作业单（第二段入口）
└── tests/                   # pytest：入口分发 + docx/pptx/pdf/epub 端到端 + 各工具单测
```

---

## 实测记录

以下均为本工具包在真实交付中验证过的结果，不是推断：

- **GB/T 1.1—2020 标准 PDF**：多栏分栏聚类 + 编号标题定级直接抽取，目次区字体子集损坏时按真实章节白名单重建。
- **21 页 PPTX**：21 条演讲者备注（约 4000 字）全部同页抽取，正文 + 备注零丢失。
- **Kindle 电子书（azw3）**：`《目的与利润(精校本)》` 转换后门禁 **E0 / W0 / I0**，含字符多重集零丢失；章节顺序按 `content.opf` 的 spine，不按文件名字典序。
- **19 份 HR 流程图文档**：mermaid 图全部收敛为「A4 竖排单图」，最大 17 节点 / 最深 12 层。
- **一次完整交付基线**：含合并单元格的 Word 报表、21 页 PPTX（含备注）、扫描件电子书全链路实测见上。

踩过的坑（含代码级修法）沉淀在 `docs/` 与源码注释里，改代码前建议先读注释里的「实测」记录。

---

## 致谢

本项目站在这些开源工作的肩膀上：

- **[markitdown](https://github.com/microsoft/markitdown)（Microsoft，MIT License）**——通用格式转换引擎，负责 xlsx/xls/csv/html/msg/rtf/odt/txt/md 等格式的稳定转换（xlsx/csv 在 markitdown 缺失时由 pandas 降级）；docx/pptx/旧版 doc/PDF/电子书走本项目的本地引擎，均是在其思路之上的自研增量。
- [PyMuPDF](https://pymupdf.readthedocs.io/)（Artifex，AGPL-3.0 / 商业双许可）——扫描件页面渲染与 PDF 处理。
- [pdfplumber](https://github.com/jsvine/pdfplumber)（MIT）——文本型 PDF 解析。
- [python-docx](https://github.com/python-openxml/python-docx)（MIT）/ [python-pptx](https://github.com/scanny/python-pptx)（MIT）——Office 文件解析。
- [pandas](https://pandas.pydata.org/)（BSD-3-Clause）/ [openpyxl](https://openpyxl.readthedocs.io/)（MIT）/ [tabulate](https://github.com/astanin/python-tabulate)（MIT）——表格降级与数据输出。
- [requests](https://github.com/psf/requests)（Apache-2.0）/ [Pillow](https://python-pillow.org/)（HPND）——图片抓取与处理。
- [beautifulsoup4](https://www.crummy.com/software/BeautifulSoup/)（MIT）/ [lxml](https://lxml.de/)（BSD-3-Clause）——XHTML DOM 渲染。
- `mobi`（许可见 PyPI 项目页）——Kindle 电子书解包。
- `pywin32`（PSF-2.0，仅 Windows）——旧版 `.doc` 的 Word COM 转换。

完整许可清单见 [NOTICE.md](NOTICE.md)。

---

## 在线 / 离线浏览器演示

无需安装 Python，直接双击打开 [`docs/demo.html`](docs/demo.html) 即可在浏览器中本地体验 `.csv` / `.txt` / `.md` → Markdown 转换（含表格渲染预览与 `.md` 下载）。单文件零外部依赖，全部处理在本地完成，不上传任何数据。

---

## RAG 预处理示例

仓库附带了一个仅依赖标准库与本包的示例脚本 `examples/rag_ingest.py`，可将整个目录转换为 Markdown，并同步生成 JSONL 元数据清单（含 `source`、`output`、`title`、`char_count`、`plain_text_length`）。加上 `--chunks` 还可按标题层级切分并输出 `chunks.jsonl`（字段：`text`、`heading_path`、`source`、`chunk_index`、`char_count`）：

```bash
# 离线合成演示（无需准备任何文档）
python examples/rag_ingest.py --demo
python examples/rag_ingest.py --demo --chunks --max-chars 1200

# 批量转换指定目录并输出 manifest.jsonl（可选 --chunks 生成 chunks.jsonl）
python examples/rag_ingest.py ./docs -o ./rag_out --recursive --chunks
```

单个超过 `--max-chars` 的代码块、表格或段落会整体保留在同一 chunk 中，避免截断语法或词句。

更多集成示例（LangChain / LlamaIndex / Haystack）与完整索引见 [examples/README.md](examples/README.md)；
其中三个框架示例均为 **mock / 未接真实框架** 的数据结构演示，未做真实框架验证。

---

## RAG 分块（chunk）

内置纯标准库分块内核 `omni_md_toolkit.chunking`，把 Markdown 直接切成 RAG-ready 分块（不依赖 tiktoken 等分词库）：

```bash
# 输出 JSONL（每行一个 chunk）；不给 -o 时打印到 stdout
omni-md-toolkit chunk "报告.md" -o chunks.jsonl
omni-md-toolkit chunk "报告.md" -o chunks.jsonl --strategy heading --max-chars 2000 --overlap-chars 200
omni-md-toolkit chunk "报告.md" -o chunks.jsonl --strategy token --max-tokens 400 --overlap-tokens 0
omni-md-toolkit chunk "报告.md" -o chunks.jsonl --meta meta.json --source "报告.md"

# 也可直接跑独立脚本或作为库调用
python scripts/chunk.py "报告.md" -o chunks.jsonl --no-keep-tables --no-keep-code
```

```python
from omni_md_toolkit.chunking import chunk_markdown

chunks = chunk_markdown(text, strategy="heading", max_chars=2000, overlap_chars=200)
```

- **策略**：`heading`（默认，优先按 h2/h3 标题分段，段内超长再按字符切）、`chars`（字符窗口 + overlap）、`token`（近似 token 上限，近似值 = `len(text)//4`）。
- **结构安全边界**：绝不在 GFM 表格行内、围栏代码块内、一个列表项中间断开；若受保护结构本身超限，则整块保留并标记 `oversize=true`（可用 `--no-keep-tables` / `--no-keep-code` 放开对应保护）。
- **JSONL 字段**：`id`（`text + char_start` 的 sha256 前缀，稳定可复现）、`text`、`heading_path`（标题路径数组）、`char_start`、`char_end`（原文半开区间，所有块并集无洞覆盖全文）、`token_count`、`oversize`；传入 `--source` 时附加 `source`。
- **`--meta` 统计**：`chunk_count`、`total_chars`、`total_tokens`、`avg_tokens`、`oversize_count`，以及覆盖校验 `coverage`（`ok` / `starts_at_zero` / `ends_at_text_length` / `no_gaps` / `gaps` / `covered_chars` / `overlap_chars`）与 `coverage_ok`、`coverage_contiguous`。
- 输入文件不存在或非法 UTF-8 时以退出码 1 返回中文报错，不直出 traceback。

---

## 语料去重（dedupe）

RAG 语料里常混入同一文档的多个副本（不同目录 / 命名 / 改了几段的旧版）。`dedupe` 纯标准库实现 SimHash 与 MinHash，按相似度聚类找出近重复 Markdown，默认**只读干跑、不删除任何文件**：

```bash
python scripts/dedupe_md.py "docs" -r                              # 递归扫描并打印重复分组
python scripts/dedupe_md.py a.md b.md --json groups.json           # 指定若干文件 + JSON 输出
python scripts/dedupe_md.py "docs" -r --algo minhash --threshold 0.9   # 换 MinHash / 调阈值
python scripts/dedupe_md.py "docs" -r --delete --confirm           # 危险：删除组内非代表文件
```

- 指纹内核在 `omni_md_toolkit.dedupe`：`simhash64(text, shingle=4, window=64)`（4-gram shingle 的 MD5 64 位哈希按位加权）、`hamming` / `similarity`，以及 128 维 MinHash；同输入两次指纹一致。
- 默认剥离 HTML 标签 / 注释与代码块噪声（`--keep-code` 可保留代码块参与指纹）；二进制或非 UTF-8 文件自动跳过。
- 相似度默认阈值 `0.92`（`>=` 阈值归为一组），每组给出代表文件、重复文件列表及各自与代表的相似度；建议先人工确认 `groups.json`，再用 `--delete --confirm` 清理。

---

## 增量摄取（ingest）

批量 Markdown 语料可先建立内容清单，之后只对**新增 / 变更**的文件重新分块或触发回调，避免每次全量重跑。纯标准库实现，无需额外依赖：

```bash
# 默认 dry-run：只输出「新增 X / 变更 Y / 未变 Z / 删除 D」差异，不写盘
omni-md-toolkit ingest --dir "语料目录" --recursive

# 写入清单（默认 .ingest.json），并对新增 / 变更文件本地分块输出到 --out（保留相对路径结构）
omni-md-toolkit ingest --dir "语料目录" --recursive --apply --chunk --out "out"

# 或执行自定义回调，{file} 为变更文件的占位符
omni-md-toolkit ingest --dir "语料目录" --recursive --apply --cmd "python chunk.py {file}"

# 机器可读输出
omni-md-toolkit ingest --dir "语料目录" --json
```

清单记录每个 `.md` 文件的相对路径、`sha256`、`mtime` 与大小；内容是否变更以 `sha256` 为准，删除的文件会自动从清单剔除。目录不存在会干净报错，清单损坏时会提示并从空清单重建。不装包时等价写法为 `python scripts/ingest_manifest.py --dir ...`（或 `python scripts/ingest.py`）。

---

## BM25 检索（bm25）

内置无第三方依赖的 BM25 关键词检索（纯标准库），对 Markdown 语料做相关性打分排序，可配合上面的 chunk 做 RAG 召回。英文按 `\w+` 小写切词，中文默认按字符 bigram 切分（无需 jieba），也可用 `--tokenizer word` 切换为整词切分。

```bash
# 递归检索目录（.md / .markdown），输出 rank / score / file:line / snippet
python scripts/bm25_search.py --dir ./docs --query "中文检索 关键词" --top 5

# 单文件 + 结构化 JSON 输出
python scripts/bm25_search.py "a.md" --query "BM25 ranking" --json

# 持久化索引并复用
python scripts/bm25_search.py --dir ./docs --index idx.json
python scripts/bm25_search.py --load idx.json --query "中文检索"

# 等价子命令写法
omni-md-toolkit bm25 --dir ./docs --query "BM25" --top 10
```

空查询、无命中、空目录均干净返回（退出码 0，结果为空）；参数或输入错误退出码 2。

---

## 中文分块与规范化

面向中文 RAG 的两个纯标准库工具（`jieba` 为可选增强，不硬依赖）：

```bash
# 中文感知分块：断点优先落在句末标点（。！？；…）/段落/列表项边界，
# 不在连续中文串中间硬切；英文仍按词与空格。输出 JSONL，char_start/char_end 完整覆盖原文。
python scripts/chunk.py "a.md" -o chunks.jsonl --strategy chars --max-chars 800
python scripts/chunk.py "a.md" --tokenizer jieba   # 已安装 jieba 时按词边界断块
omni-md-toolkit chunk "a.md" -o chunks.jsonl

# 中文 Markdown 规范化：全角数字/字母与部分标点转半角、弯引号转直引号、
# 中文标点统一（，。；：！？）、去零宽字符与 BOM、清理行尾空白并折叠多空行。
python scripts/normalize_md.py "a.md"              # 默认只预览 diff 摘要与行数变化
python scripts/normalize_md.py "a.md" --apply      # 写回原文件
python scripts/normalize_md.py "a.md" -o out.md --keep-quotes --collapse-blank
omni-md-toolkit normalize "a.md" --apply
```

`--collapse-blank` 默认开启（可用 `--no-collapse-blank` 保留多空行）；`normalize` 不指定 `--apply` / `-o` 时只预览，不改动原文件。

---

## 文档契约合规检查（doc_contract）

按一份声明式契约 JSON 检查单篇或目录 Markdown 的必需章节、标题层级、frontmatter 与正文约束，输出合规 JSON 报告。纯标准库，只读输入，不修改任何 `.md`：

```bash
# 人类可读汇总（目录默认非递归，--recursive 递归）
python scripts/doc_contract.py contract.json docs/
omni-md-toolkit doc_contract contract.json docs/ --recursive --ext .md,.markdown --ignore "drafts/*"

# CI 门禁：存在 error（或 warning）即退出码 2；JSON 报告写 stdout 单行 + 可另存文件
omni-md-toolkit doc_contract contract.json docs/ --strict --json --report report.json
```

契约 JSON 字段：

```json
{
  "name": "api-doc", "version": 1,
  "h1": {"required": true, "single": true},
  "sections": [{"title": "概述", "level": 2, "required": true, "pattern": "^概述$", "min_chars": 20}],
  "require_order": false, "max_heading_jump": 1, "max_heading_level": 6,
  "forbid_empty_sections": true, "required_frontmatter": ["title", "version"], "min_body_chars": 0
}
```

- `h1.required` / `h1.single` 控制 `missing_h1` / `duplicate_h1`；`sections` 声明必需章节（`title` 精确匹配或 `pattern` 正则匹配，声明 `level` 时同时要求该层级；`min_chars` 统计标题后到下一个同级或更高级标题之间的非空正文字符）。
- `require_order` 校验必需章节出现顺序；`max_heading_jump` 限制相邻标题层级增量并拦截越级（如 H1→H3、无 H1 起始的 H3）；`max_heading_level` 限制最高标题层级；`forbid_empty_sections` 报告空章节（warning）；`required_frontmatter` 检查必填键缺失或为空；`min_body_chars` 检查正文总字数（warning）。
- 违规含 `path` / `code` / `line` / `level` / `expected` / `actual` / `message`；输出 JSON 含 `contract` / `checked` / `compliant` / `violations` / `docs` / `summary`。退出码：`0` 正常输出报告；`1` 契约非法 / 路径缺失 / 编码错误 / 写报告失败；`2` `--strict` 存在任意 `error`，或 `--fail-on-warning` 存在任意违规。
- 与 `md_lint` / `frontmatter` 的分工：`md_lint` 是固定 41 条规则的通用质量门禁（断链、图片、表格、占位符等）；`doc_contract` 只做**用户自定义契约驱动**的章节结构与元数据合规检查，不查断链 / 表格 / 拼写。frontmatter 部分只内置简单 YAML 子集解析（`key: value`、引号字符串、简单列表），不依赖也不替代独立的 frontmatter 读写 / 语法校验工具。

---

## 参与贡献

报问题请[按模板提 issue](https://github.com/c990china/omni-md-toolkit/issues/new/choose)——**带上能复现的最小文件和完整输出**的问题会优先处理
（涉及隐私的文档请先做脱敏）。改代码请看[贡献指南](CONTRIBUTING.md)：

```bash
pip install -e ".[dev]"      # 可编辑安装 + pytest / ruff
pytest                       # 395 个测试：入口分发、docx/pptx/pdf/epub 端到端、边界用例、反向导出、新增输入格式、RAG 分块与各工具单测
ruff check src scripts tests
```

---

## 开源许可

本项目以 [MIT License](LICENSE) 发布，Copyright (c) 2026 c990china。

第三方组件各自遵循其上游许可；其中 PyMuPDF 为 AGPL-3.0 与商业双许可，
如在闭源商业产品中使用，请自行评估其商业授权要求。

