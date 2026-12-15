# Web Access

涉及联网搜索、在线事实核实、网页读取或浏览器操作时，在首次使用相关工具前先加载并遵循 `web-access`，包括其他技能中的联网步骤。纯离线任务不触发。始终遵守小红书访问禁令。

搜索或访问知无不言（wearesellers.com）必须用本地浏览器，默认先尝试 Browser MCP，不可用时回退本地 CDP。普通公开搜索与公开 URL 优先用 Codex 实时搜索直读；查 Linux.do 跳过公开搜索直走已登录浏览器，批量拉取 V2EX/HN 讨论楼层可用 `fetch-clean.mjs`。

Browser MCP 先 `browser list`，禁用跨实例 `tab list`。按 web-access 的 references/access-details.md 选目标：本次指定、个人规则、已存偏好依次优先；无偏好单实例沿用插件默认绑定，多实例首次询问。指定目标须唯一，逐次 `tab new --browser "<名称>" <url>`。只用后台任务页，禁止抢焦点，遇干扰即停。
