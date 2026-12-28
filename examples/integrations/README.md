# 真实 RAG 框架适配器示例索引 / Real RAG adapter examples

本目录收录 `omni_md_toolkit.integrations` 中三个**可选依赖**的真实适配器的最小示例，
会导入并调用真实框架对象（不是 mock）。未安装对应框架时，示例会打印安装提示并以退出码 0 退出。

安装可选依赖：

```bash
pip install "omni-md-toolkit[rag]"
# 或在仓库根目录可编辑安装
pip install -e ".[rag]"
# 或单独安装
pip install "langchain-core>=0.2" "llama-index-core>=0.10" "haystack-ai>=2.0"
```

## 示例一览

| 文件 | 适配器 | 产出 | 运行方式 |
|---|---|---|---|
| `langchain_example.py` | `OmniMdLoader(path_or_dir, chunk=...)` | `langchain_core.documents.Document(page_content, metadata)` | `python examples/integrations/langchain_example.py` |
| `llama_index_example.py` | `OmniMdReader(path_or_dir, chunk=...)` | `llama_index.core.schema.Document(text, metadata)` | `python examples/integrations/llama_index_example.py` |
| `haystack_example.py` | `OmniMdConverter(path_or_dir, chunk=...)` | `{"content", "meta"}` → `haystack.Document` | `python examples/integrations/haystack_example.py` |

三个适配器共用同一套分块元数据字段：`source`、`heading_path`、`chunk_index`、
`char_start`、`char_end`、`token_count`。`chunk` 参数可传 `None`（默认）、
`int`（`max_chars`）、策略名字符串（`heading` / `chars` / `token`）或传给
`omni_md_toolkit.chunking.chunk_markdown` 的参数字典。

更多 mock / 未接真实框架的离线示例见 [../README.md](../README.md)。
