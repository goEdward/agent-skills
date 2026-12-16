# bookmarks-to-notion

将**浏览器书签**、**未收藏的已打开标签页**或**直接发送的链接**中的电商选品整理、同款归并，按规范格式同步到 Notion 选品数据库。

## 核心能力

- **前置 Notion 检测**：执行前先验证 Notion 插件/MCP 是否已安装并登录，未就绪时先提示安装登录。
- **三种灵活来源**：
  1. **浏览器书签文件夹**（Chrome / Edge / Chromium，只读 `Bookmarks` 文件）；
  2. **未收藏的已打开标签页**（macOS 原生只读列出窗口标签页并筛出亚马逊/1688 链接，不抢焦点、不改标签）；
  3. **直接发送的链接**（聊天粘贴一条或多条链接及备注即可处理）。
- **灵活存放位置与可选归档**：每次可确认目标 Notion 数据库与状态分组（默认 `新品-待确认`）；同步后是否移动书签完全可选，不强制。
- **规范卡片格式**：商品高清主图作封面、中英文简短标题、沿用数据库默认模板、同款多链接合并归类至「亚马逊竞品链接」与「1688链接」、保留批注到「备注」。
- **写入前确认门禁**：展示归并方案表并获确认后再写入 Notion。

## 可选本地默认配置（不入库）

如需记住常用浏览器、默认 Notion 数据库及归档习惯（`archiveMode`: `"ask"` / `"move"` / `"none"`），可复制 `templates/config.example.json` 到仓库外路径：

```text
~/.config/agent-secrets/bookmarks-to-notion/config.json
```

## 脚本命令行用法

```bash
# 1. 列出本机 Chromium 系浏览器 Profile 与书签文件夹
python3 scripts/bookmarks_tool.py list-folders

# 2. 导出指定书签文件夹（自动清洗 Amazon / 1688 链接）
python3 scripts/bookmarks_tool.py export --browser chrome --profile "Profile 1" --folder "选品文件夹/准备上"

# 3. 读取未收藏的已打开标签页（macOS 支持只读扫描；加 --only-products 只保留电商链接）
python3 scripts/bookmarks_tool.py list-tabs --browser chrome --only-products

# 4. 直接清洗用户发来的链接列表
python3 scripts/bookmarks_tool.py parse-urls "https://www.amazon.com/dp/B0EXAMPLE1?th=1" "https://detail.1688.com/offer/123456789012.html"

# 5. （可选）浏览器完全退出后，安全移动书签到归档文件夹（自动备份原文件）
python3 scripts/bookmarks_tool.py move --browser chrome --profile "Profile 1" --from-folder "选品文件夹/准备上" --to-folder "选品文件夹/已同步到 notion" --ids "101,102"
```

## 触发回归用例（参考）

| 示例请求 | 预期行为 |
| --- | --- |
| 把工作浏览器里「准备上」的书签整理同步到 Notion | 触发 `bookmarks-to-notion`，检 Notion 登录态，确认来源/目标及是否归档 |
| 把我浏览器现在打开的几个亚马逊选品标签页整理放到 Notion | 触发 `bookmarks-to-notion`（标签页模式，不涉及书签移动） |
| 帮我把这 3 个亚马逊和 1688 链接建一张 Notion 选品卡 | 触发 `bookmarks-to-notion`（直发链接模式） |
| 帮我查一下我上周在浏览器里看过的一篇技术文章 | 不触发 `bookmarks-to-notion`（应交由 `web-access` 查历史） |
| 帮我把这份会议纪要整理成 Notion 文档 | 不触发 `bookmarks-to-notion`（应交由通用 Notion 技能） |
