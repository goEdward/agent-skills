---
trigger: always_on
---

# Web Access 路由规则

- 凡涉及联网研究、事实核实（含截图/网传消息真伪核查，严禁未检索直接判“未证实”）、外部网页读取、需登录/动态渲染站点（知无不言等）或查找本人浏览器历史/书签，**首次联网工具调用前必须加载并遵循 `web-access`**，含终端直读。纯离线任务不触发。
- 🚫 **小红书全局禁令（适用于所有 skill、子 Agent 与工具）**：用户账号已多次被警告，**严禁用任何浏览器打开小红书**（`xiaohongshu.com` / `xhslink.com`），包括 `browsermcp`、本地 CDP、内置 `browser` subagent、`cua-driver` 等 GUI 自动化；即使用户指定浏览器、内容需登录或需要正文/评论也不例外，也不做 curl/Jina 抓取。只用 `search_web` 公开搜索摘要（标注“仅搜索摘要”），需要正文/评论时请用户自行复制或截图提供。
- 除非用户明确指定，**不要调用 Antigravity 内置 `browser` subagent**；需真实浏览器交互/登录态时优先用已加载的 `browsermcp`（`browser` 工具），未加载或受限时直接回退 `web-access` 本地 CDP 路径（细节按 `web-access/SKILL.md` 执行）。
- **高频提速与核心社区直达**：站点例外优先。给定普通公开静态 URL 首选 `fetch-clean.mjs`，不先搜或跑 curl。追问先用已读内容，再用同一 URL 加 `--match` 查缓存，非必要不另写脚本重下；查 **L 站（linux.do）** 或遇到 **AI 模型体感/实测对比/实际限额变化或 AI 编程工具实战**（纯查官方额度除外），有登录态必须走 `browsermcp` 登录态 + 同源 JSON，跳过 `search_web`，无登录态跳过本站并说明缺口；遇到**亚马逊卖家运营实操/广告/申诉/服务商避坑**必须先查**知无不言**（需回复走登录态，纯规则/费用不扩论坛）；识别缩写后同样按意图选源，用户限定来源时遵守范围；开源/开发排障优先直追 **GitHub Issues**；查 **V 站（v2ex.com）/ HN** 优先 `fetch-clean.mjs` 公开 API 直拉原帖与回复；`search_web` 首轮限 2–3 条高区分查询，无原帖立刻换路。
- **标签页用完即关**：用 `tab new` 建任务页并记录 ID，不动用户原有标签。复用前在同批命令先 `tab select <id>`，无法确认归属即停；单轮取数完成后、回复前必须 `tab close`（或 `close-owned`），仅等用户登录/验证/接管确认时保留并说明。
- **行内附来源链接与 1 行检索覆盖**：每条核心结论、数据或案例旁直接附原始 Markdown 链接（隐藏裸 URL、不加 `title` 参数，格式如 `[站点·极短主题](url)`），签名参数如 `xsec_token` 先脱敏，**严禁把 `vertexaisearch.cloud.google.com/grounding-api-redirect/` 等超长重定向代理链接原样写进正文或表格**（须先用 `collect-pages.mjs --resolve-only` 解包或改写纯文字短标签并标“仅搜索摘要”）；表格单元格只放短来源标签，避免超长链接破坏排版或诱发复读。明确区分已读原文与搜索摘要。所有联网检索回答末尾附 1 行精简**检索覆盖**（查询数、摘要站数 / 精读原文数、主要信源及缺口；纯离线或单页纯提取免报），按实际回执如实计数。

Browser MCP 先 `browser list`，禁用跨实例 `tab list`。按 web-access 的 references/access-details.md 选目标：本次指定、个人规则、已存偏好依次优先；无偏好单实例沿用插件默认绑定，多实例首次询问。指定目标须唯一，逐次 `tab new --browser "<名称>" <url>`。只用后台任务页，禁止抢焦点，遇干扰即停。
