# Antigravity 适配说明

`sync-skills` 当前完全使用上层通用 `../../SKILL.md`，无需单独维护 Antigravity 专属版本。

## 如何启用专属覆盖（未来按需）

如果后续希望为 Antigravity 定制专有能力（例如调用 `generative_ui` 渲染交互式提交确认面板或关联自定义 Hook）：

1. 在本目录创建 `SKILL.md`（frontmatter 保持 `name: sync-skills`）。
2. 在仓库根目录运行 `python3 setup.py --maintainer`。
3. `setup.py` 会自动生成 `.local-views/antigravity/sync-skills` 并将 `~/.gemini/config/skills/sync-skills` 链接到该合并视图，优先加载本目录版本，而不影响 Codex 等其他 Agent。

## 推送后会话跟进

遵循共享契约 [ci-followup.md](../../references/ci-followup.md)，在 Antigravity 中映射到以下原生工具：

- **设立跟进**：调用 `schedule`，设置 `CronExpression: "*/5 * * * *"`、`MaxIterations: 24`、`IsDaemon: false`；`Prompt` 内写明目标仓库路径、完整 SHA、本地状态文件 `.git/sync-ci-<完整SHA>.json` 路径及终态核验与汇报要求。
- **终态停用**：核实双端作业终态并在原会话汇报后，先调用 `manage_task(Action="list")` 定位本次跟进任务，再用 `manage_task(Action="kill", TaskId=...)` 停用，避免后续空转唤醒。
- **跳过与降级**：仅改根 `README.md`、用户指定 `--wait-ci` 或明确关闭自动跟进时跳过；若 `schedule` 调用失败，在推送汇报中说明原因，继续保留后台 `ci_monitor.py` 监控。
