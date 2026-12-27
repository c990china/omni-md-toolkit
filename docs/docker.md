# Docker 使用指南

仓库自带 `Dockerfile`（`python:3.12-slim`，非 root 用户 `omdt`，`WORKDIR /data`，入口 `omni-md-toolkit`）与 `.dockerignore`，无需在宿主机安装依赖即可直接使用。

## 构建镜像

```bash
docker build -t omni-md-toolkit .
```

## 示例一：文档转换

把当前目录挂载到容器内 `/data`，直接转换宿主机上的文档（输出 Markdown 写回同一挂载目录）：

```bash
docker run --rm -v "${PWD}:/data" omni-md-toolkit convert "报告.docx"
```

目录级批量转换：

```bash
docker run --rm -v "${PWD}:/data" omni-md-toolkit pipeline "./待处理文档" --out "./md_out"
```

挂载目录需对容器内非 root 用户（uid 10001）可写；Linux 下可加 `--user "$(id -u):$(id -g)"` 以宿主机当前用户身份运行。Windows / macOS 的 Docker Desktop 通常无需额外处理。

## 示例二：docker compose

仓库提供 `docker-compose.yml`，默认把当前目录挂载到 `/data`：

```bash
docker compose build
docker compose run --rm omni-md-toolkit doctor
docker compose run --rm omni-md-toolkit convert "报告.docx"
```

## 示例三：MCP 服务

待 PR #26 合并后补充真实命令。

## 示例四：HTTP API

待 w30 合并后补充真实命令。

## 打包前自检

发版或构建镜像前，可在仓库根目录运行纯标准库自检脚本（也会随 CLI 注册为 `package_check` 子命令）：

```bash
python scripts/package_check.py
python scripts/package_check.py --json
omni-md-toolkit package_check
```

检查项：`pyproject.toml` 元数据齐全、`README.md` / `README.en.md` 存在、`__version__` 与 `pyproject` 一致、没有超过 5MB 的跟踪文件（`--max-mb` 可调）。存在问题时退出码为 1。
