# Antigravity 适配说明

`sync-skills` 当前完全使用上层通用 `../../SKILL.md`，无需单独维护 Antigravity 专属版本。

## 如何启用专属覆盖（未来按需）

如果后续希望为 Antigravity 定制专有能力（例如调用 `generative_ui` 渲染交互式提交确认面板或关联自定义 Hook）：

1. 在本目录创建 `SKILL.md`（frontmatter 保持 `name: sync-skills`）。
2. 在仓库根目录运行 `python3 setup.py --maintainer`。
3. `setup.py` 会自动生成 `.local-views/antigravity/sync-skills` 并将 `~/.gemini/config/skills/sync-skills` 链接到该合并视图，优先加载本目录版本，而不影响 Codex 等其他 Agent。

## 推送后会话跟进

默认不创建会话定时任务。普通推送确认上游后立即返回，由本机后台脚本通知。仅在用户明确要求会话跟进时，遵循[共享约定](../../references/ci-followup.md)。前台等待、一次性查询和仅改根 README 均不调度。

使用 `schedule`，设置 `CronExpression: "*/5 * * * *"`、`MaxIterations: 24` 和 `IsDaemon: false`。记录任务 ID，终态或到期时用 `manage_task(Action="kill", TaskId=...)` 停用本次任务。任务中写明仓库、完整 SHA、实际状态文件路径和截止时间。优先读取本地结果，避免重复请求。调度失败时说明缺口并保留已有后台监控。

跨项目提醒由本机脚本提供。推送回执中有历史异常时按运行链接去重，单独说明上次观察到的结果。不要为其他项目启动定时任务或再次查询。
