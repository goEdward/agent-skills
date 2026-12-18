# Codex 适配说明

`sync-skills` 当前完全使用上层通用 `../../SKILL.md`，无需单独维护 Codex 专属版本。

## 如何启用专属覆盖（未来按需）

如果后续希望为 Codex 定制专有提示词或触发规则：

1. 在本目录创建 `SKILL.md`（frontmatter 保持 `name: sync-skills`）。
2. 在仓库根目录运行 `python3 setup.py --maintainer`（Windows 下用 `python setup.py --maintainer`）。
3. `setup.py` 会自动将 `~/.codex/skills/sync-skills` 链接切换到本目录版本，且不会改动其他 Skill。

## 推送后会话跟进

遵循共享契约 [ci-followup.md](../../references/ci-followup.md)，在 Codex 中映射到以下原生工具：

- **设立跟进**：调用 Codex 当前会话的定时跟进 / heartbeat 工具，为同一仓库和完整 SHA 设立每 5 分钟检查、最长 2 小时的跟踪任务；不写入客户端内部数据库。
- **终态停用**：在原会话回报双端终态及运行链接后停用该 heartbeat；若停用受工具限制，采用有限次数调度并让后续触发保持静默。
- **跳过与降级**：仅改根 `README.md`、用户指定 `--wait-ci`、明确关闭自动跟进或当前会话无可用跟进工具时跳过，继续保留后台 `ci_monitor.py` 监控。
