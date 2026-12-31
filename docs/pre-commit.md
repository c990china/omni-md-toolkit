# 接入你自己的仓库：pre-commit 与 GitHub Action

> **English abstract**: This page shows how to plug omni-md-toolkit's Markdown quality gate into
> another repository: (1) a `pre-commit` hook configuration using the hooks declared in
> `.pre-commit-hooks.yaml`, (2) a reusable GitHub Actions workflow call (`.github/workflows/md-lint-reusable.yml`),
> and (3) the equivalent local command line. `md_lint` is read-only and exits non-zero on E-level
> findings; `fix_tables --apply` rewrites broken tables (optional hook).

## 1. pre-commit

在目标仓库根目录的 `.pre-commit-config.yaml` 中加入：

```yaml
repos:
  - repo: https://github.com/c990china/omni-md-toolkit
    rev: v1.4.0          # 换成你要固定的 tag / commit
    hooks:
      # 可选：先自动修复坏表格（会改写文件，pre-commit 检测到改动后仍会失败一次，确认后重跑即可）
      - id: omni-md-fix-tables
      - id: omni-md-lint
```

安装并运行：

```bash
pip install pre-commit
pre-commit install
pre-commit run omni-md-lint --all-files
```

- `omni-md-lint` 以只读方式体检 `.md` 文件，默认 `--fail-on error`（存在 E 级问题退出码 1）。
- `omni-md-fix-tables` 以 `--apply` 写入修复结果，放在 `omni-md-lint` 之前可让门禁看到修复后的表格。

## 2. GitHub Actions 复用工作流

在目标仓库 `.github/workflows/md-lint.yml` 中调用本仓库的可复用工作流：

```yaml
name: Markdown Lint

on:
  pull_request:
    paths: ["**/*.md"]
  push:
    branches: [main]

jobs:
  md-lint:
    uses: c990china/omni-md-toolkit/.github/workflows/md-lint-reusable.yml@v1.4.0
    with:
      paths: "docs README.md"   # 默认 "."
      strict: false             # true 时等价于 --fail-on warning
```

输入说明：

| 输入 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `paths` | string | `.` | 传给 `md_lint` 的一个或多个路径（空格分隔） |
| `strict` | boolean | `false` | `true` 时追加 `--fail-on warning` |

## 3. 本地命令行

不装 pre-commit 也可直接跑同样的门禁：

```bash
pip install omni-md-toolkit

# 单文件 / 整目录（-r 递归）
omni-md-toolkit md_lint README.md
omni-md-toolkit md_lint ./docs -r

# 一次传多个文件（与 pre-commit 传参形态一致）
omni-md-toolkit md_lint README.md docs/pre-commit.md

# 严格模式：warning 也失败（退出码 2）
omni-md-toolkit md_lint README.md --fail-on warning

# 可选：修复坏表格（默认只预览，--apply 才写盘）
omni-md-toolkit fix_tables README.md --apply
```

退出码：`0` 通过，`1` 存在 E 级问题，`2` 仅存在 W 级问题且 `--fail-on warning`，`3` 运行错误
（文件不存在 / 无法解码等）。
