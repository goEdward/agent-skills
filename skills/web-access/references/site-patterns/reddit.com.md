---
domain: reddit.com
bundled: true
aliases: [Reddit, 红迪]
updated: 2026-12-23
---

# Reddit 站点经验

## 核心原则：禁止裸拉 `.json` 接口，按需走搜索或浏览器

- **不要用默认 `curl` / `urllib` / `fetch-clean.mjs` 裸抓 `www.reddit.com/*.json`**：Reddit 对无 OAuth 通用请求稳定返回 `403 Blocked`，白白浪费轮次。
- **候选发现**：默认用 `node scripts/search-api.mjs` 搜 Reddit，查询词限定子版块或主题（如 `site:reddit.com/r/macapps "vitalsmac"`）；仅依据搜索摘要时须标注“仅搜索摘要”。需要核实正文或评论时，再按客户端规则回读原帖。
- **核实原帖评论**：确需完整楼层、具体基准数据或规范原帖链接时，按客户端规则使用浏览器新建任务页读取，用完即关。`search_web` 返回的重定向代理链先用 `node scripts/collect-pages.mjs "<url>" --resolve-only` 还原干净原链，再决定是否开页。
- **精简只读提取（避开浏览器自动翻译双语重复）**：浏览器开启网页翻译时，`shreddit-post`/`shreddit-comment` 的 `innerText` 会同时带原文与译文。优先读取属性与正文 slot（截断长度、只取所需）：

```js
eval "()=>({url:location.href,title:document.querySelector('shreddit-post')?.getAttribute('post-title')||document.title,author:document.querySelector('shreddit-post')?.getAttribute('author')||'',created:document.querySelector('shreddit-post')?.getAttribute('created-timestamp')||'',body:(document.querySelector('shreddit-post [slot=\"text-body\"]')?.textContent||'').replace(/\s+/g,' ').trim().slice(0,1200),comments:[...document.querySelectorAll('shreddit-comment')].slice(0,10).map(c=>({author:c.getAttribute('author')||'',depth:c.getAttribute('depth')||'',score:c.getAttribute('score')||'',created:c.getAttribute('created-timestamp')||'',text:(c.querySelector('[slot=\"comment\"]')?.textContent||'').replace(/\s+/g,' ').trim().slice(0,320)}))})"
```

## 内容核实注意

- **警惕同名产品混淆**：海外社区（尤其是 `r/macapps`、`r/selfhosted`、`r/homelab`）常有多个同名独立工具，检索和引用前务必核对官网域名、作者名或仓库路径，避免张冠李戴。
- 优先关注带版本号、硬件环境与长期使用周期的回复；单条点赞帖不代表普遍表现。
