---
domain: linux.do
bundled: true
aliases: [L站, L 站, LINUX DO, linuxdo]
updated: 2026-12-16
---

# Linux.do（L 站）站点经验

## 核心原则：跳过公开搜索引擎，直接走已登录浏览器 + Discourse JSON

- **默认触发场景**：遇到中文 AI 模型横评/体感对比、降智/限额/订阅性价比、AI 编程工具/Agent 实战踩坑等问题，即使提问未点名“L 站”，只要当前环境具备已登录浏览器，即主动纳入 L 站（精读 3–5 篇近期高赞/高回复帖及核心楼层）；纯查官方参数/报错码或当前无浏览器登录态时跳过，无登录态须在末尾「检索覆盖」缺口中如实注明“无登录态，未查 L 站”，绝不退回公开搜索冒充。
- **不要先用 原生搜索跑 `site:linux.do`**：L 站多数板块需要登录或屏蔽搜索引擎收录，公开搜索往往返回空结果，或混入 CSDN/IT之家等外部泛化摘要，极易误判为“L 站无讨论”。
- 需要查 L 站帖子与回复时，**直接按客户端规则打开已登录浏览器**新建任务页访问 `https://linux.do`。新建前执行[实例选择规则](../access-details.md)，不得用最近活跃窗口替代个人指定目标。

## 高效取数流程（Discourse 同源接口，跳过整页 snapshot）

1. **建页即取数**：打开 `https://linux.do`（或目标搜索页）确认已登录后，**不要先做整页 `snapshot`**（DOM 极大、易溢出落盘）。
2. **单行 `eval` 调同源 JSON**。Browser MCP 每批复用任务页都先选中已核实的 ID，即使上一次调用也在同页。以下为两批独立示例，替换占位符，选择失败立即停止。

   ```text
   tab select <id>
   goto <目标页>
   ```

   ```text
   tab select <id>
   eval "<单行同源读取函数>"
   ```

   - 首轮用 1–3 个差异化查询，优先看最相关的 3–5 篇，仅有明确证据缺口时增加查询。复用本次建页回执，不用 `tab list`。
   - 搜索主题：`fetch('/search.json?q=' + encodeURIComponent('关键词 in:title'))`，提取 `topics` 中的 `id`、`title`、`posts_count`、`like_count`、`created_at`，按回复数或时间排序选出高价值主帖。
   - 读取主帖与楼层：`fetch('/t/' + id + '.json')`，从 `post_stream.posts` 提取前若干条高赞/高相关回复（去 HTML 标签、每条截断至 200～260 字）。
   - 保留主题 ID、`post_stream.stream` 和已读楼层 ID。同一任务补读只对缺失 ID 小批请求 `/t/<主题ID>/posts.json?post_ids[]=<楼层ID>`，以页面支持情况和实际返回核实，避免重复下载主题。需判断回复关系时提取 `reply_to_post_number`，无证据不推断。

3. **严格控制单次返回体积（防截断）**：
   - Browser MCP 中 `eval` **必须写成单行**，并将返回字符串控制在 **8KB 以内**（或显式加 `--max all`），避免 10KB 硬截断导致 JSON 损坏。
4. **用完即关**：取数完毕核对任务归属并优先 `tab close <id>`（或 CDP `close-owned`），确认页面已关闭。

## 异常处理与引用

- 若页面跳转登录或返回 403/未授权，说明需要用户在该浏览器手动登录后继续，不拿外部搜索结果冒充 L 站讨论。
- 规范引用格式：`[L站·极短主题](https://linux.do/t/topic/<id>)`，注明发帖日期，区分主帖提问、高赞实测回复与个案吐槽。
