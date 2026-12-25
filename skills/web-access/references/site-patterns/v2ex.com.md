---
domain: v2ex.com
bundled: true
aliases: [V站, V 站, V2EX, v2ex]
updated: 2026-12-25
---

# V2EX（V 站）站点经验

## 核心原则：优先公开 API 直取原帖与楼层，无需开浏览器

- 原生搜索查 `site:v2ex.com` 往往只返回泛化摘要和重定向链接，缺少规范原帖地址（`https://www.v2ex.com/t/<id>`）与完整楼层回复。
- 需检索真实讨论、核实楼层反馈或获取原帖链接时，**直接用内置脚本一步拉取**（内部调用 `sov2ex` 搜索 API + V2EX 官方公开接口，单帖主帖/回复并发、多帖有界并发且遇 401/403/429 自动熔断）：
  - 搜索并连带抓回复（支持多关键词 `--q` 合并去重与 `--max-chars` 防落盘）：`node scripts/fetch-clean.mjs v2ex "关键词1" --q "关键词2" --since 2024-01-01 --limit 8 --replies 12 --concurrency 2 --max-chars 7500`
  - 需同时查 V2EX、HN 与多篇静态文档时，直接用 `node scripts/research-batch.mjs --v2ex "关键词" --url "https://..."` 一键跨源并发抓取。
  - 已知主题 ID 读取最多前 25 条返回的回复，注明实际覆盖量，不能据此声称读完全楼：`node scripts/fetch-clean.mjs v2ex-topic <id> --replies 25`
- 注意：`sov2ex` 索引中新帖的 `replies` 字段偶尔滞后（可能显示为 `0`），按日期筛选后可用 `--replies` 或 `v2ex-topic` 拉官方接口获取最新楼层。

- 排障和一手体验保留低互动复现。仅明确需要回复门槛时加 `--min-replies N --verify-counts --replies 12`。详情复核因日期或回复数淘汰后，按原顺序补位，额外检查数不超过 `--limit` 且最多 50。查看 `checked`、`rejectedDate` 和 `rejectedReplies`，预算用完不代表全站没有合格帖。
- 核实近期讨论时配合 `--verify-counts --replies 15 --no-cache`，跳过索引的提前过滤。跨楼层抽样用 `--mode spread`，追踪后续加 `--mode author` 单独读取。截断内容按回复 ID 补读，见[提取速查](../reading.md)。

## 回退与引用

- 仅在 `sov2ex` 临时超时、接口改版且无访问限制时，才回退原生搜索（标注“仅搜索摘要”）或按客户端规则走已登录浏览器。401/403/429、权限拒绝或验证时停该站，记录原因。
- 规范引用格式：`[V站·极短主题](https://www.v2ex.com/t/<id>)`，区分原帖实测、长期口碑与单条个案吐槽。
