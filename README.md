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
| `.adoc` AsciiDoc | `adoc_to_md` | 标题/列表/代码块/链接图片/表格/引用/行内格式；默认写到 stdout，`-o` 写文件，`--json` 输出 `{markdown, meta}` |
| `.org` Org-mode | `org_to_md` | 标题/列表/代码块/链接图片/表格/元数据 YAML frontmatter（`--no-frontmatter` 可关） |

### AsciiDoc / Org 转 Markdown

新增纯标准库转换器 `adoc_to_md` 与 `org_to_md`，既可直接跑独立脚本，也可通过 `omni-md-toolkit` 子命令调用：

```bash
# AsciiDoc → Markdown（默认输出到 stdout；-o 写文件；--json 机器可读）
python scripts/adoc_to_md.py "文档.adoc" -o "文档.md"
omni-md-toolkit adoc_to_md "文档.adoc" --json

# Org-mode → Markdown（默认把 #+TITLE/#+AUTHOR/#+DATE 转成 YAML frontmatter）
python scripts/org_to_md.py "笔记.org" -o "笔记.md"
omni-md-toolkit org_to_md "笔记.org" --no-frontmatter
```

- **AsciiDoc**：`= / == / ===` 标题、段落、`*`/`**`/`.` 列表、`[source,python]` + `----` 代码块、`url[text]` 链接、`image::path[alt]` 图片、`|===` 表格转 GFM、`____` 引用、粗体/斜体/行内代码/字面 `+x+`；跳过 `:toc:` 等属性行与 `//` 注释。
- **Org-mode**：`* / ** / ***` 标题（最多 6 级）、`-`/`+`/`1.` 列表、`#+BEGIN_SRC … #+END_SRC` 代码块、`[[link][desc]]` 链接与 `[[file:img.png]]` 图片、Org 表格转 GFM、粗体/斜体/`~x~`/`=x=` 行内格式、`#+BEGIN_QUOTE` / `#+BEGIN_EXAMPLE`。
- **边界**：空文件返回空内容（退出码 0）；畸形/未闭合代码块或引用块按到文件末尾容错输出；嵌套列表保留层级；UTF-8 读取失败时回退 GBK。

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

### 大文件流式转换（`convert --stream`）

几十 MB 的单文件 `.md` / `.txt` 可用 `--stream` 按块读写，内存占用有界，不再整文件读入：

```bash
omni-md-toolkit convert "大文件.md" --stream
omni-md-toolkit convert "大文件.txt" --stream --chunk-size 262144 --progress 1 --stats
omni-md-toolkit convert "大文件.md" --stream --max-bytes 10485760                    # 超过 10MB 截断并提示
omni-md-toolkit convert "大文件.md" --stream --max-bytes 10485760 --fail-on-large   # 超过直接报错
```

- `--stream` **只支持纯文本输入（`.md` / `.txt`）**；`.html`、`.docx`、`.pdf` 等走 markitdown / 本地引擎的格式不支持，传入会明确报错并以退出码 1 结束。
- 流式模式只做增量 UTF-8 解码（多字节字符不被块边界切断）、文件开头 BOM 只去一次、保留 CRLF 原样写盘；自整理（`full_reorganize` + 广告清理）与质量门禁都需要全文，因此 `--stream` 会**跳过自整理/门禁**并在 stderr 提示。
- `--chunk-size` 为读取块大小（字节，默认 1MB 即 1048576）；`--max-bytes N` 默认不限，超过时截断到前 N 个输入字节并在 stderr 提示；`--fail-on-large` 改为直接报错（退出码 1）。
- `--progress [MB]` 每处理 N MB 向 stderr 打一行进度（默认 1MB，可写成 `--progress 0.5`），stdout 不混入进度。
- `--stats` 在 stdout 输出一行 JSON：`{input_bytes, output_bytes, elapsed_ms, peak_kb}`（`peak_kb` 用 `tracemalloc` 测量）；与 `--json` 同用时并入摘要的 `stats` 字段。

---

## 核心设计：两段式交付

**第一段（脚本，确定、免费、可复现）** 管版式：合并断行、定标题层级、去页眉页脚、压空行。
**第二段（大模型，需要判断）** 管语义：拿原文对照，补回真丢的内容、按原文重建表格、修假标题。

```bash
# 第一段完成后，打印「四类待核对项」作业单（疑似缺失 / 表格问题 / 标题骨架 / 图片）
python scripts/llm_review.py "源文件.docx"
```

`llm_review.py` 仍是**离线作业单**：只做原文块与已整理 MD 的比对，不调用模型、不联网、无提示词与响应解析。作业单本身可配置：

```bash
python scripts/llm_review.py "源文件.docx" --rules-file rules.txt
python scripts/llm_review.py "源文件.docx" --template-file tpl.txt
python scripts/llm_review.py "源文件.docx" --preset strict          # default | strict | rag
python scripts/llm_review.py "源文件.docx" --format json            # stdout 输出结构化 JSON
python scripts/llm_review.py "源文件.docx" --out-list list.txt --dry-run
```

- `--rules-file PATH`：自定义检查项清单（每行一个 id：`missing` / `tables` / `headings` / `images`，`#` 开头为注释、空行忽略），替换默认四类检查；未知 id 报错退出码 1。
- `--template-file PATH`：本地文本模板，支持 `{source}`、`{md}`、`{issues}`、`{total}` 占位符（缺失占位符不报错）；`--preset default|strict|rag` 内置三套本地模板（strict 判定更严，rag 侧重分块友好性提示）。模板只影响文本作业单，`--format json` 不受影响。
- `--format json`：stdout 输出 `{source, md, issues:[{rule, severity, line, message, suggestion}], summary:{missing, tables, headings, images, total}}`；默认文本作业单仍打印到 stderr。退出码语义不变：0 = 未发现待核对项，2 = 有待核对项，1 = 出错。
- `--dry-run`：只渲染并打印作业单到 stderr，不写 `--out-list`、不改任何文件；`--out-list` 写入的仍是渲染后的文本作业单。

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

### CLI 命令参考导出（cmd_ref）

从 `cli.COMMANDS` 与各脚本的 `--help` 自动导出全部子命令的参考文档，支持 Markdown / roff man / JSON 三种格式，纯标准库、不修改任何现有脚本：

```bash
omni-md-toolkit cmd_ref                                  # Markdown 输出到 stdout
omni-md-toolkit cmd_ref --format man -o docs/omni-md-toolkit.1
omni-md-toolkit cmd_ref --format json --commands toc,split --include-aliases
omni-md-toolkit cmd_ref --offline                        # 不启动子进程，只用 COMMANDS 一句话说明
omni-md-toolkit cmd_ref --check docs/CMD_REF.md          # 文档漂移校验（只读）
```

- `md`（默认）：顶层总览表 + 每个子命令的说明与 `--help` 原文；`--commands NAME[,NAME...]` 只导出指定子命令（保持给定顺序并去重），`--include-aliases` 标注 `toc→toc_md` 等脚本映射。
- `man`：生成可由 `groff -man -Tutf8` 渲染的 roff man 页（`.TH` / `.SH` / `.TP`，转义 `\`、`-` 与行首 `.` / `'`）。
- `json`：单行 JSON（`version` + 每个命令的 `name` / `script` / `description` / `usage` / `options` / `help_text`），人类警告走 stderr。
- `--check FILE`：只读比较当前生成内容与 `FILE` 是否逐字节一致（一致退出 0，不一致退出 1 并提示重新运行 `cmd_ref -o FILE`）；`-o FILE` 写 UTF-8/LF 文件并自动建父目录。
- 单个脚本 `--help` 超时（`--help-timeout`，默认 10 秒）/ 非零 / 非 UTF-8 时该命令降级为只含说明并给 stderr 警告；`--offline` 完全不启子进程；脚本缺失或 CLI 模块不可用给中文报错并退出 1。
- 与现有命令的边界：`completion` 只生成 bash / zsh / powershell 补全脚本，`list` 只在终端列出子命令，`doctor` 只做环境自检；`readme_parity` 只比对中英 README 章节，`release_notes` 只抽 CHANGELOG——它们都不导出命令参考文档。`cmd_ref` 只读 `COMMANDS` 与脚本 `--help`，不修改任何脚本或 README。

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

### Docker 与打包自检

仓库提供 `Dockerfile`（`python:3.12-slim`，非 root 运行，`WORKDIR /data`，入口为 `omni-md-toolkit`）、`.dockerignore` 与 `docker-compose.yml`（详见 [docs/docker.md](docs/docker.md)）：

```bash
docker build -t omni-md-toolkit .
docker run --rm -v "${PWD}:/data" omni-md-toolkit convert "报告.docx"
docker run --rm -v "${PWD}:/data" omni-md-toolkit doctor
docker compose run --rm omni-md-toolkit doctor
```

挂载目录需对容器内非 root 用户可写（Linux 下可加 `--user "$(id -u):$(id -g)"`）。

### 本地 HTTP API（serve）

`serve` 用**纯标准库**（`http.server.ThreadingHTTPServer`）把核心工具暴露成 JSON API，方便其它服务或脚本调用：

```bash
omni-md-toolkit serve --root . --host 127.0.0.1 --port 8000
omni-md-toolkit serve --port 0              # 自动选端口，实际端口打印到 stderr
omni-md-toolkit serve --token secret        # 启用 Bearer token 鉴权
omni-md-toolkit serve --max-body 2097152    # 请求体上限（默认 2MB）
```

端点（POST 请求体为 JSON）：

| 端点 | 请求 | 响应 |
| --- | --- | --- |
| `POST /convert` | `{"path"}` 或 `{"content", "format?"}` | `{"markdown"}` |
| `POST /lint` | `{"path"}` 或 `{"content"}` | `{"issues": [{"rule","level","line","message"}], "ok"}` |
| `POST /fix_tables` | `{"path"}` 或 `{"content"}` | `{"markdown"}` |
| `POST /reorganize` | `{"path"}` 或 `{"content"}` | `{"markdown"}` |
| `GET /health` | — | `{"status": "ok"}` |
| `GET /version` | — | `{"name", "version"}` |

```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/version
curl -s -X POST http://127.0.0.1:8000/convert \
  -H "Content-Type: application/json" -d '{"path":"docs/a.md"}'
curl -s -X POST http://127.0.0.1:8000/lint \
  -H "Content-Type: application/json" -d '{"content":"# 标题\n\n正文。\n"}'
curl -s -X POST http://127.0.0.1:8000/fix_tables \
  -H "Content-Type: application/json" -d '{"content":"| A | A |\n| 1 | 1 |\n"}'
curl -s -X POST http://127.0.0.1:8000/reorganize \
  -H "Authorization: Bearer secret" -H "Content-Type: application/json" \
  -d '{"path":"docs/a.md"}'
```

安全与边界：只允许读取 `--root`（默认当前目录）下的文件，路径穿越（`..` 或越界绝对路径）返回 403；设置 `--token` 后缺少或错误的 `Authorization: Bearer <token>` 返回 401；请求体超过 `--max-body` 返回 413；JSON 解析失败返回 400。错误统一为 `{"error": {"code", "message"}}`。日志只写 stderr（stdout 不输出），`Ctrl+C` 优雅关闭。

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

### 接入你自己的仓库（pre-commit / GitHub Action）

本仓库自带 `.pre-commit-hooks.yaml` 与可复用工作流 `.github/workflows/md-lint-reusable.yml`，其他仓库可以直接把 Markdown 质量门禁接进提交与 CI。完整说明与更多示例见 [docs/pre-commit.md](docs/pre-commit.md)。

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/c990china/omni-md-toolkit
    rev: v1.4.1
    hooks:
      - id: omni-md-lint
      - id: omni-md-fix-tables    # 可选：--apply 修复坏表格
```

```yaml
# .github/workflows/md-lint.yml
jobs:
  md-lint:
    uses: c990china/omni-md-toolkit/.github/workflows/md-lint-reusable.yml@v1.4.1
    with:
      paths: "docs README.md"   # 默认 "."
      strict: false             # true 等价于 --fail-on warning
```

本地等价命令：`omni-md-toolkit md_lint a.md b.md`（支持一次传多个文件/目录；`--fail-on warning` 为严格模式）。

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

## 混合检索（hybrid）

多路召回 + 融合排序（纯标准库）：词法（内置 TF-IDF）+ 子串/精确短语 + 可选外部向量召回（余弦相似度）：

```bash
python scripts/hybrid_search.py --dir "语料目录" -r "关键词"                      # 默认 RRF 融合
python scripts/hybrid_search.py --dir "语料目录" -r "关键词" --top 5 --json      # 前 5 条 + JSON 结构
python scripts/hybrid_search.py --dir "语料目录" -r "关键词" --rrf-k 60          # RRF 常数 k
python scripts/hybrid_search.py --dir "语料目录" -r "关键词" --method linear --weights 0.6,0.4
python scripts/hybrid_search.py --dir "语料目录" -r "关键词" --snippet           # 截取命中片段
python scripts/hybrid_search.py --dir "语料目录" -r "关键词" \
  --vectors vec.jsonl --query-vector "0.1,0.2,0.3"                              # 三路召回
```

- 融合方式：`--method rrf`（默认，`score = Σ 1/(k + rank)`，`--rrf-k` 默认 60）或 `--method linear`（各路分数归一化后按 `--weights` 加权求和；权重个数须等于召回路数）。
- 向量文件为 JSONL，每行 `{doc_id, vector}`；查询向量用 `--query-vector` 传入，或放一行 `{"doc_id": "__query__", "vector": [...]}`。
- `--json` 输出 `{"hits": [{"id", "path", "score", "sources": {"bm25": rank, ...}}]}`；`--top N` 取前 N 条（默认 10，0 不限）；`--snippet [N]` 截取命中片段（默认 120 字符）。
- 空查询、空语料、向量文件为空 / 缺维度 / 维度不一致、权重个数不符均以退出码 1 给出清晰中文报错。
- 也注册为子命令：`omni-md-toolkit hybrid --dir "语料目录" -r "关键词"`。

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

## 目录树与文件清单（dir_tree）

扫描任意目录，输出可视化目录树（`├──` / `└──` / `│`）与逐文件清单（大小、修改时间、扩展名、可选 sha256），带忽略规则、深度限制与体量汇总，纯标准库、只读扫描：

```bash
python scripts/dir_tree.py ./docs                                   # 目录树 + 汇总块
python scripts/dir_tree.py ./docs --depth 2 --show-size --show-mtime
python scripts/dir_tree.py ./docs --ext .md,.markdown --sort size --top 10
python scripts/dir_tree.py ./docs --ignore "*.tmp" --ignore-file .gitignore --hidden
python scripts/dir_tree.py ./docs --format json -o tree.json --csv files.csv
omni-md-toolkit dir_tree ./docs --format csv --sha256
```

- 与 `corpus_stats` 的区别：`corpus_stats` 统计 Markdown **正文内容**（标题、代码围栏、语言占比、分块预览），`dir_tree` 只看**文件系统层面**的目录结构与文件体量，不解析任何正文、不读取文件内容（开了 `--sha256` 才读文件算哈希）。
- 与 `ingest` / `site_map` 的区别：`ingest` 产出 sha256 变更清单、`site_map`（若已启用）生成 `sitemap.xml` 与导航 JSON；`dir_tree` 不联网、不生成 XML / 导航 JSON，只导出目录树与文件清单。
- 忽略规则：默认跳过 `.git` / `__pycache__` / `.pytest_cache` / `.ruff_cache` / `*.egg-info` 与 `.` 开头的隐藏项（`--hidden` 打开）；`--ignore GLOB` 可重复（支持 `*.tmp`、`docs/_draft/*`、`_*/` 目录模式），`--ignore-file FILE` 支持 `#` 注释与 `!` 取反（按相对 POSIX 路径匹配，目录忽略后整棵子树跳过）。
- 导出：`--format tree|json|csv`（默认 tree）；`--format json` 输出 `root` / `summary`（目录数、文件数、总字节、按扩展名统计、最大文件 Top-N）/ `entries`；`--format csv` 或 `--csv FILE` 导出逐文件 CSV（列 `path,ext,bytes,mtime,sha256`）；`-o FILE` 把主输出写入 UTF-8 文件（自动建父目录），`--csv FILE` 可与树输出同时使用。
- 符号链接默认不跟随、不递归，`--follow-symlinks` 打开并用 `Path.resolve()` 集合做环检测；缺失目录 / 文件当目录 / 无读权限 / `--ignore-file` 非法时中文报错、退出码 `1`，不产生半成品输出文件。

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
## 反链图与 Graphviz 导出（wiki_graph）

扫描一个 Markdown 知识库目录，解析文档间所有链接，产出反链 JSON（`backlinks.json`）与 Graphviz 有向图（`graph.dot`）；纯标准库、不联网、不改动任何输入 `.md`：

```bash
python scripts/wiki_graph.py "知识库目录"                      # 写入 <DIR>/_wiki_graph/backlinks.json 与 graph.dot
python scripts/wiki_graph.py "知识库目录" --out out --format both
python scripts/wiki_graph.py "知识库目录" --format dot --dot graph.dot
python scripts/wiki_graph.py "知识库目录" --out - --json       # 只向 stdout 输出单行 JSON
python scripts/wiki_graph.py "知识库目录" --check-anchors --include-external
```

- 与既有工具的边界：`md_lint` 是固定规则质量门禁，`toc` / `split --index` 只处理单文件标题结构；`link_audit` 做链接/锚点完整性与有限修复并输出错误清单，`site_map` 产出站点地图与导航标题树，`fts_index` 做全文检索索引。本工具只做**目录级引用图与反链导出**，不建索引、不校验整站可达性。
- 链接解析口径（跳过围栏代码块 ``` / ~~~ 与行内代码反引号片段，除非 `--include-code`）：行内链接与图片（支持括号配平与 `<...>` 含空格目标）、引用式链接与 `[id]: target` 定义行、wiki 链接 `[[Page|Alias]]` / `[[Page#Anchor]]`（`--no-wikilinks` 关闭）、原始 HTML `<a href>` / `<img src>`（`--no-html-links` 关闭）、自动链接 `<https://...>`（仅 `--include-external` 进入 `edges`）。
- 目标解析：`urlsplit` 分离路径 / 查询 / 片段，`%20` 解码与反斜杠归一；相对当前文档解析 `./` / `../`，无扩展名优先匹配 `.md` / `.markdown`，目录匹配 `README.md` / `index.md`；精确匹配优先，大小写不敏感回退记 `resolved_casefold: true`；越出根目录记 `broken`。`--check-anchors` 用 GitHub 风格 slug（含重复标题 `-1` / `-2`）校验锚点，缺失记 `anchor_missing`。
- 输出自洽：`backlinks[b]` 恰为 `edges` 中 `resolved == b` 且 `status == "ok"` 的条目，`summary` 给出 docs / links / resolved / broken / external / orphans / backlink_edges；`--json` 时 stdout 单行 JSON、人类日志走 stderr。
- DOT：`digraph wiki_graph { ... }`，节点为相对路径并转义 `"` 与 `\`，边为 `"source" -> "target"`，损坏边加 `[style=dashed, color=red]`；重复运行除 `generated` 外字节一致。
- 也注册为子命令：`omni-md-toolkit wiki_graph "知识库目录"`。

## YAML frontmatter（frontmatter）

读写 Markdown 文件开头的 YAML frontmatter，纯标准库实现（不依赖 PyYAML，仅支持常用子集：字符串与引号、数字、布尔、简单列表 `- item` / `[a, b]`、嵌套一层映射）。解析与写回以 `scripts/frontmatter.py` 为准；w18 的 `meta_extract.py` 若存在，其 `title/author/date/keywords` 的简单 `key: value` 口径与此保持一致。

```bash
python scripts/frontmatter.py get doc.md                   # 打印整段（YAML 文本）
python scripts/frontmatter.py get doc.md --json            # 结构化 JSON
python scripts/frontmatter.py get doc.md title             # 打印单个值（缺失退出码 1）
python scripts/frontmatter.py set doc.md draft true        # 自动类型化（布尔/数字）
python scripts/frontmatter.py set doc.md code 007 --raw    # --raw 强制字符串
python scripts/frontmatter.py set doc.md draft --delete    # 删除键（无需 VALUE）
python scripts/frontmatter.py check doc.md --strict        # 校验语法，有问题退出码 1
```

- `set`：文件无 frontmatter 时在首行创建 `---` 块；更新保留原有正文、CRLF 换行与 UTF-8 BOM；`VALUE` 与 `--delete` 互斥，既没给 VALUE 也没给 `--delete` 会干净报错。
- `check`：检查非法缩进、未闭合引号 / 列表 / `---`、重复 key、tab 缩进；不加 `--strict` 只报告不失败。
- 边界：无 frontmatter / 空文件按空数据处理；frontmatter 不在文件开头时当普通正文；非 UTF-8 文件干净报错。
- 也注册为子命令：`omni-md-toolkit frontmatter get doc.md title`。

---

## RSS / Atom 订阅源生成（feed_gen）

扫描 Markdown 目录，以文档 frontmatter 元数据（标题、日期、作者、摘要、标签、链接）为主生成合法的 RSS 2.0 / Atom 1.0 订阅源 XML（纯标准库，不联网、无新增依赖）：

```bash
# 默认递归扫描，在 <DIR>/_feed_gen 下写出 rss.xml 与 atom.xml
python scripts/feed_gen.py "docs" --base-url https://example.com --title "我的博客"

# 单一格式输出到 stdout（可配 --json 输出单行摘要）
python scripts/feed_gen.py "docs" --format rss --out - --json
python scripts/feed_gen.py "docs" --format atom -o atom.xml --include-content

# 只读校验产物是否与当前内容一致（一致退出 0，漂移退出 1）
python scripts/feed_gen.py "docs" --format rss --check docs/_feed_gen/rss.xml
```

- **元数据取自 frontmatter**：文档开头 `---` 块内的 `title` / `date` / `pubDate` / `updated` / `author` / `authors` / `description` / `summary` / `tags` / `categories` / `guid` / `link`；缺失时按「首个 H1 → 文件名主干」「文件 mtime」「正文首段（截断 200 字符）」「`--author` → 未知作者」回退。日期输出 RSS RFC 822、Atom RFC 3339（UTC）；非法 frontmatter 降级为无 frontmatter 并在 stderr 警告。
- **与其它工具的区别**：`site_map`（若已启用）产出站点地图 `sitemap.xml` 与导航 `nav.json`，`frontmatter`（若已启用）读写 YAML frontmatter 子集，`meta_extract` 只抽单文件元数据；`feed_gen` 只做 RSS/Atom 订阅源，不做 sitemap 协议、导航树或改写输入 `.md`。
- XML 用 `xml.etree.ElementTree` 构建并做转义与非法控制字符剥离；`--include-content` 为 RSS 条目附加 `content:encoded`，Atom 条目始终含 `content type="html"`，正文只渲染标题/段落/列表/围栏代码与行内强调、代码、链接的最小安全子集。
- 支持 `--format rss|atom|both`、`--out` / `-o`（文件或目录，`-` 为 stdout）、`--base-url`、`--sort date|path`、`--limit N`、`--ext`、`--recursive` / `--no-recursive`、`--ignore GLOB`、`--check FILE`、`--json`。

### 目录与锚点（toc）

`toc` 在原有 `--depth` / `--prefix` / `--ordered` 基础上，支持写回目录与锚点校验：

```bash
# 生成带 GitHub 风格 slug 锚点的链接目录（--links 为显式写法，默认即链接）
python scripts/toc_md.py "长文.md" --links --depth 3

# 写回文件：替换 <!-- toc --> … <!-- /toc --> 之间内容；没有标记则插到首个标题后（--write 同义）
python scripts/toc_md.py "长文.md" --insert
omni-md-toolkit toc "长文.md" --write

# 校验文件内 [text](#anchor) 是否指向本文件存在的标题；--strict 缺失时退出码 1
python scripts/toc_md.py "长文.md" --check --strict

# 机器可读：{toc, anchors, missing}
python scripts/toc_md.py "长文.md" --json
```

- slug 规则：小写、去标点、空格转 `-`，保留中文 / 字母 / 数字 / `-` / `_`，重复标题追加 `-1` / `-2`；标题里的行内代码、链接、强调先剥掉标记再算 slug。
- 围栏代码块里的 `#` 与 `[x](#y)` 均不当作标题或链接；TOC 标记区块内的生成内容也不会被二次收录（重复 `--insert` 幂等）。
- 无标题、空文件或只有代码块 `#` 时保持清晰中文报错；`--check` 在无标题文件上仍会报告缺失锚点。

---

## HTML 转 Markdown（html_to_md）

纯标准库（`html.parser`，不依赖 bs4 / lxml）的 HTML → Markdown 转换，支持 `scripts/html_to_md.py` 直接运行与 `omni-md-toolkit html_to_md` 子命令：

```bash
omni-md-toolkit html_to_md page.html                 # 输出到 stdout
omni-md-toolkit html_to_md page.html -o page.md      # 写出到文件
omni-md-toolkit html_to_md - < page.html             # 从 stdin 读取
omni-md-toolkit html_to_md page.html --main-only     # 正文抽取：去导航/页脚/广告等
omni-md-toolkit html_to_md page.html --base-url https://example.com/a/   # 相对链接转绝对
omni-md-toolkit html_to_md page.html --no-images     # 去掉图片
```

- 元素映射：h1–h6、p、ul/ol（嵌套）、li、GFM 表格（表头 + 对齐）、围栏代码块（保留 `language-xxx`）、嵌套 blockquote、`[text](href)`、`![alt](src)`、strong/b、em/i、行内 code、br、hr、dl/dt/dd。
- 实体解码、折叠多余空行、丢弃注释；`--main-only` 按文本密度挑主容器并剔除 script/style/nav/footer/header/aside/form/iframe/noscript/svg。
- 边界：空 HTML、畸形/未闭合标签、script 内文本不泄漏、超大属性值；文件编码先试 UTF-8 再回退 GBK，失败给出干净报错（退出码 1）。

---

## XLSX 转 Markdown（xlsx_to_md）

纯标准库（`zipfile` + `xml.etree`）解析 OOXML，不依赖 openpyxl / pandas。每个工作表输出一段 Markdown：`## <sheet 名>` + GFM 表格。子命令 `omni-md-toolkit xlsx_to_md`，也可直接 `python scripts/xlsx_to_md.py`。

```bash
python scripts/xlsx_to_md.py "报表.xlsx"                          # 输出同名 报表.md
python scripts/xlsx_to_md.py "报表.xlsx" -o out.md --sheet "明细"  # 只导指定工作表
python scripts/xlsx_to_md.py "报表.xlsx" --max-rows 50            # 截断数据行并加省略说明
python scripts/xlsx_to_md.py "报表.xlsx" --json                   # 结构化 sheets → rows
```

- 单元格：共享字符串表、内联字符串、数字、公式缓存值（无缓存留空）、布尔（`TRUE` / `FALSE`）、空单元格占位；列数按全体最大列对齐。
- 日期：按 `styles.xml` 的 numberFormat 粗判日期并格式化；`--raw-numbers` 保留原始数值。
- 合并单元格：默认只保留左上角首值、其余置空；`--merge-fill` 用首值填满整个区域。
- 隐藏工作表默认跳过（`--include-hidden` 打开）；完全空行跳过。
- 边界：空工作簿输出空文件；单格表正常成表；损坏/非法 zip 与缺文件给中文干净报错（退出码 1）。

---

## MCP 服务（mcp）

内置一个**纯标准库**的 MCP（Model Context Protocol）stdio 服务，让 Claude Desktop / Cursor 等 MCP 客户端直接调用本工具集的 Markdown 能力：

```bash
omni-md-toolkit mcp            # 启动 stdio 服务（逐行 NDJSON 的 JSON-RPC 2.0）
omni-md-toolkit mcp --help     # 查看暴露的工具清单
```

暴露 5 个工具，均以文件路径 `path` 作为必需参数：

| 工具 | 作用 | 可选参数 |
| --- | --- | --- |
| `convert` | 任意受支持文档 → 整理后的 Markdown 文本 | `pdf_engine`、`clean`、`keep_decor` |
| `lint` | Markdown 只读体检 → JSON 问题列表 | `source`、`max_per_rule` |
| `reorganize` | 版式自整理（断行、标题层级、空行） | `dedup`、`proj_md` |
| `fix_tables` | 修复损坏 / 列数不齐的 GFM 表格 | `collapse` |
| `ad_clean` | 清理文字型广告行 | `keywords` |

客户端配置示例（Claude Desktop，`claude_desktop_config.json`）：

```json
{
  "mcpServers": {
    "omni-md-toolkit": {
      "command": "omni-md-toolkit",
      "args": ["mcp"]
    }
  }
}
```

Cursor（`.cursor/mcp.json`）同理：

```json
{
  "mcpServers": {
    "omni-md-toolkit": {
      "command": "omni-md-toolkit",
      "args": ["mcp"]
    }
  }
}
```

未安装命令行入口时，也可以直接指向脚本：

```json
{
  "mcpServers": {
    "omni-md-toolkit": {
      "command": "python",
      "args": ["scripts/mcp_server.py"]
    }
  }
}
```

服务只走 stdio：stdout 仅输出协议帧，日志写 stderr；`tools/call` 结果放在 `content: [{type: "text", text: ...}]`，出错返回 `isError: true` 与可读原因。

---

## 版本与发布说明（release_notes）

从 `CHANGELOG.md` 按 Keep-a-Changelog 风格抽取版本段，或校验版本号三处一致（只读，不实际发版）：

```bash
python scripts/release_notes.py                                # 最新已发布版本的发布说明
python scripts/release_notes.py --version 1.4.0                # 指定版本
python scripts/release_notes.py --unreleased                   # [Unreleased] 段
python scripts/release_notes.py --version 1.4.0 --json         # 结构化输出
python scripts/release_notes.py -o notes.md                    # 写入文件（默认 stdout）
python scripts/release_notes.py --check                        # 版本一致性校验
python scripts/release_notes.py --check --json                 # 结构化校验结果
```

- 默认取最新的**已发布**版本段（跳过 `[Unreleased]`）；版本段从 `## [x.y.z] - date` 到下一个 `##`。
- `--json` 输出 `{version, date, sections: {added, changed, fixed, removed}}`。
- `--check` 校验 `pyproject.toml` 的 version、`src/omni_md_toolkit/__init__.py` 的 `__version__`、CHANGELOG 最新已发布版本三者一致；不一致打印差异并退出码 1（`--json` 给结构化结果），没有已发布版本段按缺失报错。
- CHANGELOG 缺失、版本不存在、空段、非标准标题行均以退出码 1 给出清晰报错，不直出 traceback。
- 也注册为子命令：`omni-md-toolkit release_notes --check`。

---

## Markdown 结构差异（md_diff）

比较两个 Markdown 文件的结构变化，纯标准库实现，逐行流式读取，围栏代码块内的 `#` 不算标题：

```bash
python scripts/md_diff.py old.md new.md                 # 人类可读差异报告
python scripts/md_diff.py old.md new.md --json          # 结构化 JSON
python scripts/md_diff.py old.md new.md --summary       # 只打印统计行
python scripts/md_diff.py old.md new.md --exit-code     # 有差异退出码 1（默认 0）
python scripts/md_diff.py old.md new.md --ignore-whitespace
omni-md-toolkit md_diff old.md new.md --json
```

- 解析结构树：标题（层级 + 文本）、段落、代码块（语言 + 内容 SHA-1 哈希）、表格（表头 + 行数）、列表项、链接 / 图片 URL 集合。
- 报告内容：新增 / 删除 / 移动的标题、段落与列表项改动摘要、代码块增删改、表格列 / 行变化、链接增删。
- `--json` 输出 `{"headings": {"added", "removed", "moved"}, "text": {...}, "code": {"added", "removed", "modified"}, "tables": {"added", "removed", "modified"}, "links": {"added", "removed"}}`。
- 边界处理：空文件按空文档正常比较；文件缺失 / 不是文件时输出中文错误并以退出码 `1` 结束；无标题文档只比较其余结构。

---

## 文件名规范化（name_norm）

批量规范化目录里的 Markdown 及配套资源文件名（纯标准库），默认只输出计划、不落盘：

```bash
python scripts/name_norm.py ./docs                          # dry-run：列出 rename/keep/collision/exists
python scripts/name_norm.py ./docs --recursive --ext .md,.png
python scripts/name_norm.py ./docs --apply --map map.json   # 才真正重命名，并导出 old→new 映射
```

- 规范化规则作用于文件名主干、扩展名原样保留：全角转半角、剔除 Windows 非法字符 `<>:"/\|?*` 与控制字符、连续空白与 `-`/`_` 折叠为 `--space` 指定的连接符（默认 `-`，可选 `_` 或空格）、去首尾空白与连接符；`--ascii-lower` 仅小写 ASCII 字母；`--max-stem`（默认 80，下限 1）截断超长主干且不留末尾连接符；规范化后为空回退 `unnamed` 并警告；已规范化的文件名保持不变（幂等）。
- 碰撞保护：同一目录下两个源文件规范化为同一目标名时标记 `collision`，**存在任何碰撞时即使 `--apply` 也不执行任何重命名**；目标名已存在且不是本次重命名源时标记 `exists` 并跳过；仅大小写差异的改名走临时名两步法；不跨目录移动，`.git` 与 `_` 开头目录默认跳过，`--ignore GLOB` 排除；符号链接与目录不重命名。
- 输出：默认人类可读计划表与汇总；`--json` 输出 `scanned` / `plan`（`old`、`new`、`status`、`rel_dir`）/ `summary`（`rename`、`keep`、`collision`、`exists`）。`--map FILE` 写出 `{"old_rel_path": "new_rel_path"}` 映射 JSON，供后续链接修复流程使用——**本线只产出映射，不改文件内容、也不改文档内部链接**。
- 等价子命令：`omni-md-toolkit name_norm ./docs --json`。

## 站点地图与导航（site_map）

扫描整个 Markdown 文档目录，生成标准站点地图 `sitemap.xml` 与结构化导航 `nav.json`，供静态文档站与 RAG 语料索引使用（纯标准库，XML 由 `xml.etree.ElementTree` 生成，不新增依赖）：

```bash
python scripts/site_map.py "docs"                                  # 输出到 docs/_site_map
python scripts/site_map.py "docs" --out ./site --base-url https://example.com/docs/
python scripts/site_map.py "docs" --out - --json                   # 只向 stdout 输出单行 JSON
python scripts/site_map.py "docs" --no-recursive --depth 2 --exclude "drafts/*"
```

- 与 `toc`（`scripts/toc_md.py`）只生成**单文件**目录、`split --index` 只生成**单文件**拆分索引不同，`site_map` 做的是**目录级站点地图 + 导航 JSON 导出**，不修改任何输入 `.md` 文件。
- 默认递归扫描 `*.md` / `*.markdown`，跳过 `_` 开头目录与 `.git`；`--no-recursive` 只扫当前层，`--exclude GLOB` 可重复排除，`--depth 1-6`（默认 3）限制进入 `headings` 的标题层级。
- `sitemap.xml`：标准 XML 声明 + `urlset`，每篇文档一条 `<url>`，含 `<loc>` 与 `lastmod`（文件 `mtime` 的 `YYYY-MM-DD`，不写 `changefreq`）；`--base-url` 末尾斜杠有无均归一，`<loc>` 按 `/` 分隔并做 URL 编码，未提供时使用相对路径并在 XML 注释中说明。
- `nav.json`：`{"base_url", "generated", "count", "docs": [{"path", "url", "title", "lastmod", "headings": [{"level", "text", "slug"}]}]}`；标题取首个 H1（跳过围栏代码块，缺省回退文件名去扩展名），slug 为 GitHub 风格（小写、去标点、空格转 `-`，重复标题追加 `-1` / `-2`）。
- 目录不存在 / 不是目录 / 无 Markdown 文件时输出中文错误并以退出码 `1` 结束，不生成半成品文件；`--json` / `--out -` 的 stdout 为单行可解析 JSON。已注册为子命令：`omni-md-toolkit site_map docs`。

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
│   ├── plugins.py           # 第三方插件发现与加载（entry point 分组 `omni_md_toolkit.commands`）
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
│   ├── llm_review.py         # 语义核对作业单（第二段入口）
│   ├── search_md.py          # 本地 Markdown 全文检索（纯标准库）
│   ├── encoding_fix.py       # 编码探测与修复（BOM / UTF-8 / GBK，纯标准库）
│   └── llm_review.py         # 语义核对作业单（第二段入口）
└── tests/                   # pytest：入口分发 + 端到端 + 各工具单测 + hypothesis 属性测试 + golden 快照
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

## 导出 JSONL（jsonl）

`jsonl` 复用 `chunking.chunk_markdown(strategy="heading")` 的标题与围栏代码块边界逻辑，把 Markdown 按标题切成「记录」并导出 JSONL，供 RAG / 导入器消费（默认按 h2 切、不打包、不做 overlap）：

```bash
omni-md-toolkit jsonl "报告.md" -o records.jsonl
omni-md-toolkit jsonl "报告.md" --split h2 --max-chars 2000 --min-chars 20 -o records.jsonl
omni-md-toolkit jsonl --dir docs --recursive --json -o records.jsonl
omni-md-toolkit jsonl "报告.md" --include-frontmatter -o records.jsonl   # 依赖 scripts/frontmatter.py
python scripts/jsonl_export.py "报告.md" --split h3
```

- **与 `chunk` 的差异**：`chunk` 输出 RAG 分块（`id/text/heading_path/char_start/char_end/token_count/oversize`），会按 `--max-chars` 打包并支持 overlap；`jsonl` 输出按标题切分的记录（`id/path/heading/heading_path/level/text/line_start/line_end`），默认按 h2 切、不打包、不做 overlap，行号由 chunk 的字符区间换算。
- **切分开关**：`--split h1|h2|h3` 选择切段标题级别；`--max-chars N` 仅对超长段再按段落续切（不切围栏代码块，沿用 chunking 的结构保护边界）；`--min-chars N` 过滤空段/短段。
- **`--include-frontmatter`**：把 frontmatter 解析结果合并进每条记录的 `meta` 字段；依赖 `scripts/frontmatter.py`，该脚本缺失时会以退出码 1 干净报错提示缺依赖（不自行解析）。
- **稳定 `id`**：`path#heading-slug`，slug 与 `toc_md.base_slug` 同规则（小写、去标点、空格→`-`、保留中文/字母/数字），重复标题追加 `-1` / `-2`；无标题文件整篇一条记录、`heading` 为空、`id` 为 `path#`；空文件跳过。
- **`--json` 统计**：输出 `{files, records, skipped}`（此时记录写到 `-o`）；`--dir DIR --recursive` 遍历目录（默认只扫顶层），`path` 为相对目录的 POSIX 路径。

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

## 离线打包与哈希校验（bundle_export）

把 Markdown 目录及其正文引用的图片/本地资源离线打成一个 ZIP，并在 ZIP 末尾写入逐文件 SHA-256 清单 `checksums.json`；纯标准库实现，不联网、不改输入文件，重复打包（固定时间戳/权限位与压缩级别）产出字节一致的 ZIP。与既有功能的边界：`batch` 侧重批量转换与断点续跑、`ingest` 只产出 sha256 变更清单、`dir_tree` 只做目录树与文件清单；本命令只做**只读收集 + ZIP 归档 + SHA-256 校验**。

```bash
# 打包：默认输出 <DIR>/_bundle_export/<目录名>.zip（自动排除 _ 开头目录、.git 与输出目录）
omni-md-toolkit bundle_export "语料目录"
omni-md-toolkit bundle_export "语料目录" -o out.zip --all-assets --checksums sums.json --json
omni-md-toolkit bundle_export "语料目录" --no-assets --ext .md --ignore "drafts/*" --level 9

# 校验：逐条比对 ZIP 条目与清单的 SHA-256 / 字节数，并检查缺失、多余与不安全 arcname
omni-md-toolkit bundle_export --verify out.zip --json
omni-md-toolkit bundle_export --verify out.zip --checksums sums.json
```

- **收集口径**：递归扫描 `*.md` / `*.markdown`（大小写不敏感），跳过 `.git`、`_` 开头目录、`--ignore` glob 与输出目录；解析正文链接/图片（跳过围栏代码块与行内代码，支持括号配平、`<...>` 空格目标、`%20`、反斜杠归一与去查询/片段），命中本地资源按相对 POSIX 路径入包；外部 URL、越界 `..` 引用与不存在的图片只告警不中断；`--no-assets` 只收文档，`--all-assets` 收齐目录下所有匹配 `--asset-ext` 的文件；不跟随符号链接。
- **`checksums.json` 校验口径**：`{"algorithm": "sha256", "files": N, "entries": [{"path", "sha256", "bytes", "kind": "doc"|"asset"}]}`，仅包含被打包文件（不含 `checksums.json` 自身）；`--verify` 对 ZIP 内每个文件重算 SHA-256 与字节数，条目集合必须与清单完全一致，绝对路径、盘符或含 `..` 的 arcname 记入 `unsafe`；一致退出码 0，任何不一致退出码 1。验收口径为解包后逐文件重算 sha256 与清单 `entries` 一一相等。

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

## 配置文件（config）

项目根目录可放置统一的 `.omni.toml`（也可用 `--config PATH` 显式指定）。生效顺序为 **内置默认值 → 配置文件 → 环境变量**：

```toml
[defaults]
out_dir = "out"        # convert 未指定 -o 时的默认输出目录
lang = "zh"
jobs = 1
verbose = false

[paths]                # 输入/输出路径别名（任意字符串键值）
input = "docs"
output = "dist"

[lint]
fail_on = "error"      # md_lint 判定失败门槛：error / warning / none
```

```bash
omni-md-toolkit config show                     # 打印生效配置与来源
omni-md-toolkit config show --json              # 机器可读（含 precedence / file / env / effective）
omni-md-toolkit config validate                 # 校验语法与取值；未知键给警告
omni-md-toolkit config validate --strict        # 未知键/警告也返回退出码 1
```

- 环境变量覆盖：`OMNI_OUT_DIR`、`OMNI_LANG`、`OMNI_JOBS`、`OMNI_VERBOSE`、`OMNI_LINT_FAIL_ON`。
- 文件不存在 / 空文件时 `show` 使用默认值（`validate` 报未找到）；非法 TOML、类型错误或 `--strict` 下的未知键退出码为 1。
- Python 3.11+ 使用标准库 `tomllib`；3.10 若未安装 `tomli` 会退回极简解析（节、字符串、整数、布尔值），遇到不支持语法时给出「需要 tomli 或 python3.11+」提示。
- 不装包时等价写法：`python scripts/config_md.py show|validate ...`。

---

## 离线 SQLite FTS5 索引（fts_index）

把 Markdown 语料导出为单个离线 SQLite 数据库并建立 FTS5 全文索引（纯标准库 `sqlite3`，不联网、不新增依赖），支持按 `sha256` 增量更新、关键词检索与索引统计。与现有功能的边界：

- `search_md` 是逐次扫描文件做子串 / 正则匹配，不建索引；
- `bm25` 是内存 BM25 + JSON 索引文件，无 SQL 查询入口；
- `ingest` 只维护 sha256 变更清单，不建全文索引；
- `fts_index` 则是**单文件 SQLite + FTS5 虚表**，可直接用 SQL 查询，`query` / `stats` 只以只读模式打开数据库。

```bash
# 构建索引（默认递归扫描 .md / .markdown，默认库为 <DIR>/.fts_index.sqlite3）
python scripts/fts_index.py build "语料目录" --recursive
python scripts/fts_index.py build "语料目录" --db idx.sqlite3 --ignore "drafts/*" --json

# 关键词检索（--match any 为 OR，默认；all 为 AND；--top 默认 10；--snippet 默认 120 字符）
python scripts/fts_index.py query "全文检索 keyword" --db idx.sqlite3 --top 5
python scripts/fts_index.py query "中文 hello" --db idx.sqlite3 --match all --json

# 索引统计（文档数、总字符、索引字节数、数据库路径、最近构建时间）
python scripts/fts_index.py stats --db idx.sqlite3 --json

# 等价子命令写法
omni-md-toolkit fts_index build "语料目录" --recursive
```

- **增量更新**：`build` 按 `documents.sha256` 判断新增 / 变更 / 未变 / 删除，仅重建变更行；`--json` 输出 `{"scanned", "added", "updated", "unchanged", "removed", "db"}`（单行到 stdout，人类日志与警告走 stderr）。
- **中文分词口径**：英文 / 数字按 `\w+` 小写切词，连续中文串按字符 bigram 切分（空格连接写入 `tokens` 列），查询串用同一套切词逻辑并逐词加引号转义后以 `OR` / `AND` 拼接，含 `AND` / `OR` / `NOT` / `*` / `"` / `:` / `-` 的查询均按字面词安全处理，不会触发 FTS5 语法错误。
- **只读与降级**：`query` / `stats` 以只读 URI 打开数据库，不建库、不写盘；数据库不存在、损坏、缺表或 `--db` 指向目录时中文报错并返回非零退出码。BOM 会被剥离后正常入库，非法 UTF-8 文件跳过并给出 stderr 警告。
- **FTS5 不可用**：若当前 Python 的 SQLite 未编译 FTS5（`no such module: fts5`），`build` 会给出「当前 SQLite 不支持 FTS5」的中文提示并以退出码 1 结束。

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

## 性能基准（bench）

`bench` 子命令（`scripts/bench_md.py`）用确定性合成语料对转换 / 分块 / 检索 / 体检跑可复现基准，纯标准库实现（`time.perf_counter` + `tracemalloc`），输出 Markdown 报告或 JSON：

```bash
omni-md-toolkit bench                                      # medium 规模，Markdown 表格到 stdout
omni-md-toolkit bench --scale small --repeat 3
omni-md-toolkit bench --only convert,chunk --scale large
omni-md-toolkit bench --json -o bench.json                 # 机器可读基线
omni-md-toolkit bench -o REPORT.md                         # 含机器信息 / Python 版本 / git commit
omni-md-toolkit bench --baseline base.json --check --threshold 20
```

- 基准项：`convert`（合成 Markdown/HTML 吞吐 MB/s）、`chunk`（大文档分块 chunks/s）、`search`（合成语料查询 QPS）、`lint`（合成文档 docs/s）；`--only` 逗号分隔选择。
- 每项重复 `--repeat N`（默认 3）取中位数与 p90；`--scale small|medium|large` 控制语料规模（large 默认重复 3 次也可在约 60 秒内跑完）。
- 某一步测量异常只记录原因并跳过，不中断其他项；缺失依赖模块（如分块/检索）时在报告注明。
- `--json` 输出 `{"bench": {"<name>": {"median_ms", "p90_ms", "mb_per_s", "peak_kb"}}}`（分块/检索/体检附带对应速率字段）。
- `--baseline FILE.json --check` 与基线比较，中位耗时退化超过 `--threshold`（默认 20%）时退出码 1。

---

## HTML 报告（report）

把 `md_lint` 体检、`corpus_stats` 语料统计和 `eval` 检索评估结果汇总成一个**单文件、可离线打开**的 HTML 报告。纯标准库（字符串模板 + `html.escape`），不引入 jinja2，也不加载任何外部资源：

```bash
# 先分别生成机器可读结果（也可把 .md 文件或目录直接传给 --lint）
omni-md-toolkit md_lint ./docs --json > lint.json
omni-md-toolkit eval --corpus ./docs --gold gold.jsonl --json > eval.json

# 组合渲染成一个离线 HTML 报告
omni-md-toolkit report --lint lint.json --stats ./docs --eval eval.json -o report.html --title "语料体检报告"

# 只统计目录，且不内联样式（纯结构 HTML）
python scripts/report_md.py --stats ./docs -o report.html --no-css
```

- 输入可任意组合（至少提供一个）：`--lint FILE`、`--stats DIR`、`--eval FILE`；未提供的部分在报告中注明「已跳过」。
- 报告包含顶部摘要卡片（问题数 / 文件数 / 字符数）、问题表格（文件 / 规则 / 级别 / 行号 / 消息，按 E/W/I 着色）、语料统计表、逐文件明细与检索评估表。
- 所有文件名、消息、标题等动态内容均经 HTML 转义，输入里的 `<script>` 等载荷不会原样进入页面。
- 边界：未给任何输入时打印用法提示并以退出码 `2` 结束；输入文件缺失、非法 JSON、目录为空或输出路径为目录时干净报错（退出码 `1`），不输出 traceback。

---

## 参与贡献

报问题请[按模板提 issue](https://github.com/c990china/omni-md-toolkit/issues/new/choose)——**带上能复现的最小文件和完整输出**的问题会优先处理
（涉及隐私的文档请先做脱敏）。改代码请看[贡献指南](CONTRIBUTING.md)，整体结构与两段式数据流见[架构说明](docs/ARCHITECTURE.md)：

```bash
pip install -e ".[dev]"      # 可编辑安装 + pytest / ruff
pytest                       # 375 个测试：入口分发、docx/pptx/pdf/epub 端到端、边界用例、反向导出、新增输入格式、RAG 分块与各工具单测
ruff check src scripts tests
mypy src                     # 类型检查（宽松起步，仅检查 src/）
pytest --update-snapshots    # 有意调整输出时重写 tests/snapshots/ golden 快照
```

解析器健壮性另有确定性 fuzz 测试（`tests/test_fuzz_parsers.py`，固定随机种子 `20261227`，约 200 组畸形 Markdown），不引入新依赖，覆盖 `md_lint` / `md_reorganizer` / `fix_tables` / `convert` 四个入口。

---

## 开源许可

本项目以 [MIT License](LICENSE) 发布，Copyright (c) 2026 c990china。

第三方组件各自遵循其上游许可；其中 PyMuPDF 为 AGPL-3.0 与商业双许可，
如在闭源商业产品中使用，请自行评估其商业授权要求。

