# Web Access

涉及联网搜索、在线事实核实、网页读取或浏览器操作时，在首次使用相关工具前先加载并遵循 `web-access`，包括其他技能中的联网步骤。纯离线任务不触发。始终遵守小红书访问禁令。

搜索或访问知无不言（wearesellers.com）必须用本地浏览器，默认先尝试 Browser MCP，不可用时回退本地 CDP。普通公开搜索与公开 URL 优先用 Codex 实时搜索直读；查 Linux.do 跳过公开搜索直走已登录浏览器，批量拉取 V2EX/HN 讨论楼层可用 `fetch-clean.mjs`。

Browser MCP 未指定实例时沿用插件默认绑定；若有个人指定，先用 `browser list` 核对唯一目标，每次用 `tab new --browser "<名称>" <url>`，无法确认不盲开、不改全局默认。
