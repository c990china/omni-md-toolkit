<!-- 感谢贡献！把适用的项填上，其余可以删掉。 / Thanks for contributing! Fill in what applies and delete the rest. -->

## 改了什么 / What changed

<!-- 一两句话：为什么改、怎么改 / Motivation and approach, in a sentence or two -->

## 关联 issue / Related issues

<!-- 例如 Fixes #12；没有就写「无」/ e.g. Fixes #12, or "none" -->

## 如何验证 / How I verified it

<!-- 写清实际跑过的命令与关键输出，例如 ruff / pytest / 手工跑子命令 / Commands you actually ran and key output -->

```bash
ruff check src scripts tests
pytest
```

## 是否更新测试 / README / Tests and docs

- [ ] 新逻辑或缺陷修复带了对应的测试（用内存生成样例，不依赖外部样本）
- [ ] 纯文档改动，无需新增测试
- [ ] 命令行行为有变化时，已更新 README / SKILL.md 里的对应说明
- [ ] 需要更新 `docs/ARCHITECTURE.md` 时已同步
- [ ] 已在 `CHANGELOG.md` **追加**条目（只追加，不改写历史条目；由对应 lane 负责）

## CI 自查 / CI self-check

- [ ] `ruff check src scripts tests` 本地 All checks passed
- [ ] `pytest` 本地全过
- [ ] 已知 CI 的 `test`（Python 3.10 / 3.12 / 3.14 × ubuntu / windows）与 `build`（Build distribution）两个 job 需要全过

## 说明 / Notes

<!-- 口径变化、兼容性、已知限制 / Behavior changes, compatibility, known limitations -->
