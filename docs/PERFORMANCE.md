# 性能基准 / Performance

本文档记录 omni-md-toolkit 的可复现微基准。所有数据来自真实运行（不是估算），用于观察不同链路的相对开销与回归趋势，不构成任何性能承诺。

## 如何复现

在仓库根目录执行：

```bash
python benchmarks/benchmark.py --runs 3
# 机器可读输出（便于保存/对比）
python benchmarks/benchmark.py --runs 3 --json
```

脚本只依赖仓库声明的运行依赖，会在临时目录里即时生成合成样例（DOCX / PPTX / 文本型 PDF / 200 节 Markdown），不会写入或依赖任何外部样本文件：

| 场景 | 实际命令（由脚本以子进程执行） | 样例规模 |
| --- | --- | --- |
| `docx_convert` | `python scripts/convert.py bench.docx -o out/bench.md --no-gate` | 37,484 字节，60 段正文 + 8 张表格（68 blocks） |
| `pptx_convert` | `python scripts/convert.py bench.pptx -o out/bench.md --no-gate` | 75,329 字节，21 页幻灯片（含正文条目与演讲者备注） |
| `pdf_text_extract` | `python scripts/convert.py bench.pdf -o out/bench.md --no-gate` | 6,998 字节，12 页文本型 PDF |
| `md_reorganizer` | `python scripts/md_reorganizer.py bench.md` | 33,698 字节，200 节 Markdown |
| `md_lint` | `python scripts/md_lint.py bench.md` | 33,698 字节，200 节 Markdown |
| `rag_ingest_demo_chunks` | `python examples/rag_ingest.py --demo --chunks -o out --max-chars 1200` | 3 个合成文件（`.md` / `.txt` / `.csv`） |

计时口径：对每个场景重复 `--runs` 次，取每次从进程启动到退出的 wall-clock 时间（含 Python 解释器与子进程启动开销），表中给出中位数、最小值、最大值与各次原始值。`--no-gate` 仅用于让转换微基准只测转换+自整理链路；完整交付仍应走带门禁的默认路径。

## 实测环境

```text
time (UTC) : 2026-12-27T07:56:10Z
platform   : Windows-10-10.0.18363-SP0 (AMD64)
processor  : Intel64 Family 6 Model 60 Stepping 3, GenuineIntel
cpu_count  : 8
python     : 3.12.6
omni-md-toolkit : 1.4.0
markitdown      : 0.1.10
python-docx     : 1.2.0
python-pptx     : 1.0.2
PyMuPDF         : 1.24.14
pdfplumber      : 0.11.11
pandas          : 3.1.2
```

## 实测结果（3 次运行，单位：毫秒）

| 场景 | 样例 | 中位数 ms | 最小 ms | 最大 ms | 各次 ms |
| --- | --- | ---: | ---: | ---: | --- |
| `docx_convert` | 37,484 字节，68 blocks | 822.2 | 807.1 | 966.4 | 822.2, 807.1, 966.4 |
| `pptx_convert` | 75,329 字节，21 slides | 987.9 | 863.7 | 1046.7 | 1046.7, 863.7, 987.9 |
| `pdf_text_extract` | 6,998 字节，12 pages | 1553.1 | 1465.5 | 2185.7 | 1465.5, 2185.7, 1553.1 |
| `md_reorganizer` | 33,698 字节，200 sections | 475.0 | 452.9 | 697.6 | 697.6, 452.9, 475.0 |
| `md_lint` | 33,698 字节，200 sections | 464.8 | 376.4 | 568.8 | 376.4, 568.8, 464.8 |
| `rag_ingest_demo_chunks` | 3 synthetic files | 5091.0 | 4034.3 | 7474.6 | 7474.6, 4034.3, 5091.0 |

原始输出：

```text
Environment
  time (UTC): 2026-12-27T07:56:10Z
  platform  : Windows-10-10.0.18363-SP0 (AMD64)
  processor : Intel64 Family 6 Model 60 Stepping 3, GenuineIntel
  cpu_count : 8
  python    : 3.12.6
  omni-md-toolkit: 1.4.0
  markitdown: 0.1.10
  python-docx: 1.2.0
  python-pptx: 1.0.2
  PyMuPDF: 1.24.14
  pdfplumber: 0.11.11
  pandas: 3.1.2

Benchmark results (3 runs each, milliseconds)
| scenario | input | median ms | min ms | max ms | runs ms |
| --- | --- | ---: | ---: | ---: | --- |
| docx_convert | 37484 bytes, 68 blocks | 822.2 | 807.1 | 966.4 | 822.2, 807.1, 966.4 |
| pptx_convert | 75329 bytes, 21 slides | 987.9 | 863.7 | 1046.7 | 1046.7, 863.7, 987.9 |
| pdf_text_extract | 6998 bytes, 12 pages | 1553.1 | 1465.5 | 2185.7 | 1465.5, 2185.7, 1553.1 |
| md_reorganizer | 33698 bytes, 200 sections | 475.0 | 452.9 | 697.6 | 697.6, 452.9, 475.0 |
| md_lint | 33698 bytes, 200 sections | 464.8 | 376.4 | 568.8 | 376.4, 568.8, 464.8 |
| rag_ingest_demo_chunks | 3 synthetic files (.md / .txt / .csv) | 5091.0 | 4034.3 | 7474.6 | 7474.6, 4034.3, 5091.0 |
```

## 解读与注意事项

- 绝对值受 CPU、磁盘、杀毒/索引服务和依赖版本影响；跨机器比较请以自己环境重跑的 `--runs` 结果为准。
- `rag_ingest_demo_chunks` 每次会启动 3 次 `convert.py` 子进程（demo 含 `.md` / `.txt` / `.csv` 三个文件），因此主要反映多次进程启动 + 小文件转换 + 分块的端到端开销。
- 文本型 PDF 抽取在 12 页合成样例上约 1.5 秒，主要耗时在 `pdfplumber` 字符级布局聚类；扫描型 PDF 不在此基准内（脚本只渲染页面，识别由当前视觉模型完成）。
- 离线浏览器演示页 `docs/demo.html` 完全在浏览器内存中处理文件，不经过 Python 进程，因此不纳入本基准。
- 这是文档与可观测性基线：后续如改动转换/整理内核，可重跑同一命令对比中位数变化。
