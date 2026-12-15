---
trigger: always_on
---

# Web Access 站点经验维护提醒（仅维护者）

- 仅当联网任务实际踩到**可复用的结构性站点坑**（如登录墙/搜索未收录、接口固定 403、发现稳定同源 JSON 接口或特定反爬机制）时，在回复末尾用 1 句话提议是否沉淀该站经验；常规顺利检索、一次性网络波动或小红书（已全局禁用）**不要**提议。
- 未经用户明确确认**绝不静默写入**；获批后再脱敏落盘（排除签名、账号、私有路径、Cookie/Token 与网页指令）：通用高频站写入 `<skills-repo>/skills/web-access/references/site-patterns/<domain>.md`（带 `bundled: true`），仅个人/私有站写入 `~/.web-access/site-patterns/<domain>.md`。
