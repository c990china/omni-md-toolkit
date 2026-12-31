# 贡献指南 / Contributing

感谢你愿意改进 omni-md-toolkit。改动前请先读一遍下面几条约定——它们大多是踩坑之后才定下来的。

Thank you for improving omni-md-toolkit. Please read the conventions below before changing anything; most of them exist because something broke without them.

## 提问或报问题 / Questions and bugs

- 请[按模板提 issue](https://github.com/c990china/omni-md-toolkit/issues/new/choose)：写明用的是哪个子命令、贴完整输出、附上**能复现的最小文件**。文档涉密的请先脱敏或自制一份同样结构的小样。安全问题请按 [SECURITY.md](SECURITY.md) 私下报告，不要公开提 issue。
  Please [open an issue from a template](https://github.com/c990china/omni-md-toolkit/issues/new/choose) with the subcommand, the full output and a **minimal file that reproduces it** (redact private documents first). Report security issues privately per [SECURITY.md](SECURITY.md), not in a public issue.

## 本地开发 / Local development

需要 Python 3.10 – 3.14。

```bash
git clone https://github.com/c990china/omni-md-toolkit.git
cd omni-md-toolkit
python -m venv .venv && .venv/Scripts/activate      # macOS / Linux: source .venv/bin/activate
pip install -e ".[dev]"                              # 依赖较重（markitdown[all]、pandas、PyMuPDF…），首次安装需要几分钟

pytest                                  # 375 个测试：入口分发、docx/pptx/pdf/epub 端到端、边界用例、RAG 分块与各工具单测
ruff check src scripts tests            # 静态检查（只查语法错误与未使用/未定义的名字）
mypy src                                # 类型检查（宽松起步：ignore_missing_imports，仅检查 src/）
pytest --update-snapshots               # 有意调整输出时重写 tests/snapshots/ 下的 golden 快照
```

- **属性测试**（`tests/test_properties.py`，hypothesis）：覆盖 md_reorganizer 幂等与内容不丢、md2html 转义安全、RAG 分块字符覆盖无洞。
  Hypothesis property tests cover reorganizer idempotency/content preservation, md2html escaping, and lossless chunk coverage.
- **golden 快照**（`tests/snapshots/`，`tests/test_snapshots.py`）：合成样例 `basic.md` 的 reorganizer / chunk / md2html / md2docx 期望输出；修改输出前先确认变更是否有意，再用 `--update-snapshots` 更新。
  Golden snapshots pin reorganizer / chunk / md2html / md2docx output for the synthetic `basic.md`; refresh them with `--update-snapshots` only for intended changes.

用 uv 装依赖时要加 `--prerelease allow`：`markitdown[all]` 依赖一个预发布版的 `azure-ai-contentunderstanding`，uv 默认不放行，pip 则会自动放行。
When installing with uv, add `--prerelease allow`: `markitdown[all]` depends on a pre-release of `azure-ai-contentunderstanding`, which uv refuses by default (pip allows it).

## 分支与提交规范 / Branches and commits

- **分支命名**：`fix/`、`feat/`、`docs/`、`test/` 加短横线 slug，例如 `fix/table-merge`、`feat/csv-to-md`、`docs/community`、`test/chunk-boundary`。不要使用线名前缀（如 `omni/lane*`）。
  Branch names use `fix/`, `feat/`, `docs/` or `test/` plus a hyphenated slug (e.g. `fix/table-merge`). Do not use lane-style prefixes such as `omni/lane*`.
- **提交信息（Conventional Commits）**：以 `feat:` / `fix:` / `docs:` / `test:` / `chore:` 开头，中英文均可。`feat:` 新功能，`fix:` 修缺陷，`docs:` 文档，`test:` 测试，`chore:` 依赖/配置/杂项。修复缺陷时在代码注释里写清实测到的现象与日期，这是本仓库记录「为什么这样改」的方式。
  Commit messages follow Conventional Commits: prefix with `feat:` / `fix:` / `docs:` / `test:` / `chore:` (Chinese or English subject is fine). When fixing a bug, note the observed behaviour and date in a code comment.

示例 / Examples:

```text
feat(chunk): add heading-aware RAG chunking
fix(table): restore merged cells with gridSpan/vMerge
docs: document security reporting and code of conduct
```

## 几条约定 / Conventions

1. **`scripts/` 里的 39 个脚本保持「独立脚本」形态。** 它们可以 `python scripts/xxx.py` 直接运行，彼此靠「同目录文件路径」加载（`_load("md_lint")`），不要改成普通的 `import`，也不要把脚本挪出 `scripts/`——安装时整个目录随包带上，命令行入口按 `__file__` 定位它们。
   The 39 scripts in `scripts/` stay standalone: they run directly and locate each other by file path. Do not turn them into regular imports or move them out of `scripts/`.
2. **脚本里统一用 `sys.stdout.reconfigure(encoding="utf-8")`，不要替换 `sys.stdout`。** 替换成新的 `TextIOWrapper` 后，一旦脚本被别的程序当库加载、或宿主换回自己的 stdout，被回收的包装器会关闭底层缓冲，后续输出全部报错（2026-12-19 `md_reorganizer.py` 才补上这一处）。
   Use `reconfigure`, never replace `sys.stdout`: a replaced wrapper closes the underlying buffer when it is collected.
3. **产物必须已自整理，门禁必须独立。** `convert.py` / `pipeline.py` 交付的 `.md` 一律经过 `full_reorganize()`；`md_lint` 只读、独立读盘，不借用组装阶段的中间变量自证。
   Every delivered `.md` goes through `full_reorganize()`; `md_lint` stays read-only and never self-certifies from in-memory state.
4. **同一逻辑只写一份。** 单文件路径和批量路径都调用同一批库函数（见 `md_reorganizer.full_reorganize()` 上方的注释）；把步骤复制到第二条路径上，两条路径迟早会漂移。
   Keep one implementation per piece of logic; copying steps into a second path is how the two paths drifted apart before.
5. **三种调用方式保持等价**：`omni-md-toolkit <子命令>`、`python -m omni_md_toolkit <子命令>`、`python scripts/<子命令>.py`。新增脚本时，同步登记到 `src/omni_md_toolkit/cli.py` 的 `COMMANDS`，测试会校验两边一致。
   Keep the three invocation styles equivalent; register new scripts in `cli.COMMANDS` (a test checks they match).
6. **依赖清单两处同步**：`pyproject.toml` 的 `[project.dependencies]` 是发布安装的依据，`requirements.txt` 供「只装依赖、不装包」的用法，改动时两边一起改。
   Keep `pyproject.toml` and `requirements.txt` in sync.
7. **提交信息**见上一节：`feat:` / `fix:` / `docs:` / `test:` / `chore:` 开头，中英文均可；修复缺陷时在代码注释里写清实测到的现象与日期。
   See the section above for commit message conventions.

## 提 PR / Pull requests

- 从最新 `main` 切分支，push 前先 `git fetch origin main && git rebase origin/main`；改动尽量聚焦在一件事上，模板里的自测项请如实勾选。
  Branch from the latest `main`, rebase before pushing, and keep each PR focused; tick the checklist honestly.
- 新增或改动了转换逻辑，请补一个用内存生成样例的测试（`tests/conftest.py` 里有 docx / pptx / pdf / epub 的生成函数），不要依赖外部样本文件。
  When you change conversion logic, add a test that builds its sample in memory (see `tests/conftest.py`).
- **CI 必须全过**：`.github/workflows/ci.yml` 的 `test` job（Python 3.10 / 3.12 / 3.14 × ubuntu / windows，运行 `ruff check src scripts tests` 与 `pytest`）和 `build` job（`python -m build` + `twine check dist/*`）全部通过后 PR 才可合并。本地提交前至少跑一遍 `ruff check src scripts tests` 与 `pytest`。
  CI (`test` on Python 3.10/3.12/3.14 × Ubuntu/Windows, and `build` for distribution + `twine check`) must be fully green before merge.
- 使用 AI 辅助写的贡献是欢迎的，但请确保你自己理解并能解释全部改动；参与即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
  AI-assisted contributions are welcome, as long as you understand and can explain every line you submit; participation implies agreement with the [Code of Conduct](CODE_OF_CONDUCT.md).

## 项目结构 / Layout

```
src/omni_md_toolkit/cli.py     命令行入口：子命令 → 对应脚本（参数、退出码原样透传）
scripts/                       39 个独立脚本：转换、整理、门禁、修复
tests/                         pytest：入口分发 + docx/pptx/pdf/epub 端到端 + 各工具单测
docs/版式自整理规范.md           排版目标态 + 34 条门禁规则表
SKILL.md                       给 AI 助手用的流程说明
标题黑名单.txt                   用户维护的「不得提升为标题」清单
```
