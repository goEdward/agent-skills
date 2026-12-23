# Web Access

涉及联网搜索、在线事实核实、网页读取或浏览器操作时，在首次使用相关工具前先加载并遵循 `web-access`，包括其他技能中的联网步骤。纯离线任务不触发。

严禁用任何浏览器打开小红书（`xiaohongshu.com` / `xhslink.com` 及子域），包括 Browser MCP、本地 CDP、内置浏览器及 GUI 自动化，也不做 curl/Jina 抓取；即使用户指定浏览器或需要正文/评论也不例外，只用公开搜索摘要并标注“仅搜索摘要”，正文/评论请用户提供。

搜索或访问知无不言（wearesellers.com）必须用本地浏览器，默认先尝试 Browser MCP，不可用时回退本地 CDP；遇到亚马逊卖家运营实操、广告/申诉/服务商避坑问题（纯规则/费用除外）必须先查知无不言。普通公开搜索与公开 URL 优先用 Codex 实时搜索直读；查 Linux.do 或遇到 AI 模型体感/实测对比/实际限额变化或 AI 编程工具实战（纯查官方额度除外），有登录态必须跳过公开搜索直走同源 JSON，无登录态时跳过并在缺口明示；识别缩写后同样按意图选源，用户限定来源时遵守范围；开源/开发排障优先直追 GitHub Issues，批量拉取 V2EX/HN 讨论楼层可用 `fetch-clean.mjs`。

任务页用完即关：用 `tab new` 建页并记录 ID，不动用户原有标签；复用前同批先 `tab select <id>`，无法确认归属即停；单轮取数完成后、回复前必须 `tab close`（或 CDP `close-owned`），仅等用户登录/验证/接管确认时保留并说明。

每条核心结论、数据或案例旁附脱敏原始 Markdown 链接（隐藏裸 URL、不加 `title` 参数，如 `[站点·极短主题](url)`，`xsec_token` 等签名参数先脱敏），**严禁把 `vertexaisearch.cloud.google.com/grounding-api-redirect/` 等超长重定向代理链接原样写进正文或表格**（须先用 `collect-pages.mjs --resolve-only` 解包或改写纯文字短标签并标“仅搜索摘要”）；表格单元格只放短来源标签，明确区分已读原文与“仅搜索摘要”。所有联网检索回答末尾默认用 1 行精简汇报**检索覆盖**（纯离线或单页纯提取免报）：查询数、摘要站数 / 精读原文数（论坛调研另含去重候选、精读帖、实读回复）、主要信源及缺口，按实际工具回执如实计数。

Browser MCP 先 `browser list`，禁用跨实例 `tab list`。按 web-access 的 references/access-details.md 选目标：本次指定、个人规则、已存偏好依次优先；无偏好单实例沿用插件默认绑定，多实例首次询问。指定目标须唯一，逐次 `tab new --browser "<名称>" <url>`。只用后台任务页，禁止抢焦点，遇干扰即停。
