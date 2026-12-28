# Examples 索引 / Examples index

本目录收录 `omni-md-toolkit` 的离线示例。除 `rag_ingest.py` 的本地转换外，
所有第三方框架集成示例都是 **mock / 未接真实框架** 的数据结构演示，
不导入、不安装、不调用真实框架，也没有做过真实框架验证；示例不联网、不下载模型、
不引入未声明的付费依赖。

## 示例一览

| 文件 | 用途 | 运行方式 | 依赖 | Mock 状态 |
|---|---|---|---|---|
| `rag_ingest.py` | 批量把文档转成 Markdown，输出 `manifest.jsonl`；加 `--chunks` 输出标题感知分块 `chunks.jsonl` | `python examples/rag_ingest.py --demo -o ./rag_demo_out`；`python examples/rag_ingest.py ./docs -o ./rag_out --chunks --max-chars 1200` | 标准库 + `omni-md-toolkit` | 非 mock：真实的本地转换与分块 |
| `rag_langchain.py` | 在 `rag_ingest.py` 分块结果上演示 LangChain `Document`（`page_content`/`metadata`）的数据结构与离线检索 | `python examples/rag_langchain.py --demo -o ./rag_langchain_out`；`python examples/rag_langchain.py ./docs -o ./rag_out --max-chars 800 --query "heading"` | 标准库 + `omni-md-toolkit`；**不需要安装 LangChain** | **mock / 未接真实 LangChain**；输出每条记录带 `mock: true` 与 `mock_note` |
| `rag_llamaindex.py` | 演示 LlamaIndex `TextNode`（`text`/`metadata`/稳定 `node_id`）的数据结构与离线检索 | `python examples/rag_llamaindex.py --demo -o ./rag_llamaindex_out`；`python examples/rag_llamaindex.py ./docs -o ./rag_out --max-chars 800 --query "heading"` | 标准库 + `omni-md-toolkit`；**不需要安装 LlamaIndex** | **mock / 未接真实 LlamaIndex**；输出每条记录带 `mock: true` 与 `mock_note` |
| `rag_haystack.py` | 演示 Haystack `Document`（`content`/`meta`/稳定 `id`）的数据结构与离线检索 | `python examples/rag_haystack.py --demo -o ./rag_haystack_out`；`python examples/rag_haystack.py ./docs -o ./rag_out --max-chars 800 --query "heading"` | 标准库 + `omni-md-toolkit`；**不需要安装 Haystack** | **mock / 未接真实 Haystack**；输出每条记录带 `mock: true` 与 `mock_note` |
| `rag_mock_common.py` | 上述 mock 示例共用的辅助函数：`chunks.jsonl` 校验读取、JSONL 写入、离线关键词重叠排序、mock 声明文本 | 非独立运行入口，由三个 mock 示例导入 | 标准库 | 辅助模块，服务于 **mock / 未接真实框架** 示例 |

## 三个框架 mock 示例的共同输出契约

运行任意一个框架示例后，输出目录（`-o`）包含：

- 每个源文件一份同名 `.md`；
- `manifest.jsonl`：转换元数据；
- `chunks.jsonl`：复用 `rag_ingest.py` 的分块结果（`text`、`heading_path`、`source`、`chunk_index`、`char_count`，目标块长由 `--max-chars` 控制，默认 1200；单个超长代码块/表格/段落整体保留）；
- 框架文档 JSONL：
  - `rag_langchain.py` → `langchain_documents.jsonl`，字段 `framework`、`mock`、`mock_note`、`page_content`、`metadata`；
  - `rag_llamaindex.py` → `llamaindex_nodes.jsonl`，字段 `framework`、`mock`、`mock_note`、`node_id`、`text`、`metadata`；
  - `rag_haystack.py` → `haystack_documents.jsonl`，字段 `framework`、`mock`、`mock_note`、`id`、`content`、`meta`。

所有记录均显式包含 `"mock": true`，且 `mock_note` 明确写明「mock / 未接真实框架：未接入真实 X，仅演示数据结构映射，未做真实框架验证」。
`--query` 触发的检索只是本地关键词重叠排序（keyword overlap），**不是**任何真实框架的 retriever / index / document store。

## 注意事项

- 这些示例用于展示「转换产物 / `chunks.jsonl` → 框架文档对象」的字段映射方式，**不代表**已完成 LangChain / LlamaIndex / Haystack 的真实集成或验证。
- 接入真实框架时，请自行安装对应依赖并把 `rag_mock_common.py` 的 mock 检索与 dataclass 替换为真实框架 API；
  本仓库不把未声明的框架或付费依赖加入安装清单。
- `--demo` 使用内存中生成的合成 `.md` / `.txt` / `.csv` 样例，可完全离线运行。

真实 RAG 框架适配器示例（LangChain / LlamaIndex / Haystack，可选依赖）见 [integrations/README.md](integrations/README.md)。
