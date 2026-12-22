# Codex 适配说明

`sync-skills` 当前完全使用上层通用 `../../SKILL.md`，无需单独维护 Codex 专属版本。

## 如何启用专属覆盖（未来按需）

如果后续希望为 Codex 定制专有提示词或触发规则：

1. 在本目录创建 `SKILL.md`（frontmatter 保持 `name: sync-skills`）。
2. 在仓库根目录运行 `python3 setup.py --maintainer`（Windows 下用 `python setup.py --maintainer`）。
3. `setup.py` 会自动将 `~/.codex/skills/sync-skills` 链接切换到本目录版本，且不会改动其他 Skill。

## 推送后会话跟进

默认不创建会话定时任务。普通推送确认上游后立即返回，由本机后台脚本通知。仅在用户明确要求会话跟进时，遵循[共享约定](../../references/ci-followup.md)。前台等待、一次性查询和仅改根 README 均不调度。

用当前会话的 heartbeat 跟进同一仓库和完整 SHA。每 5 分钟一次，最多 24 次，最长 2 小时。记录任务 ID，终态或到期时删除对应 heartbeat。任务中写明仓库、完整 SHA、实际状态文件路径和截止时间。优先读取本地结果，避免重复请求。调度失败时说明缺口并保留已有后台监控。

跨项目提醒由本机脚本提供。推送回执中有历史异常时按运行链接去重，单独说明上次观察到的结果。不要为其他项目启动定时任务或再次查询。
