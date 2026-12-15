---
domain: reddit.com
bundled: true
aliases: [Reddit, 红迪]
updated: 2026-12-15
---

# Reddit 站点经验

## 核心原则：禁止裸拉 `.json` 接口，按需走搜索或浏览器

- **不要用默认 `curl` / `urllib` / `fetch-clean.mjs` 裸抓 `www.reddit.com/*.json`**：Reddit 对无 OAuth 通用请求稳定返回 `403 Blocked`，白白浪费轮次。
- **快速摸底**：优先用原生搜索限定子版块或产品域名（如 `site:reddit.com/r/macapps "vitalsmac"`），快速定位高互动帖与主要争议点；仅依据摘要时须标注“仅搜索摘要”。
- **核实原帖评论**：确需完整楼层、具体基准数据或规范原帖链接时，按客户端规则使用浏览器新建任务页读取，用完即关。

## 内容核实注意

- **警惕同名产品混淆**：海外社区（尤其是 `r/macapps`、`r/selfhosted`、`r/homelab`）常有多个同名独立工具，检索和引用前务必核对官网域名、作者名或仓库路径，避免张冠李戴。
- 优先关注带版本号、硬件环境与长期使用周期的回复；单条点赞帖不代表普遍表现。
