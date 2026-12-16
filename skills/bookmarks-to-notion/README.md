# bookmarks-to-notion

将本地浏览器（Chrome / Edge / Chromium）中收集的电商选品书签整理、同款归并，按规范格式批量同步到 Notion 选品数据库，并在完成后安全归档书签。

## 核心能力

- **前置 Notion 检测**：执行前自动检查 Notion 插件/MCP 是否已安装并登录，未就绪时先提示安装登录。
- **灵活定位来源与去向**：不写死书签目录和 Notion 位置；支持自动扫描本机浏览器书签文件夹，每次运行可确认源文件夹、归档文件夹及目标 Notion 数据库/状态（默认 `新品-待确认`）。
- **规范卡片格式**：产品高清主图作封面、中英文简短标题、沿用数据库默认模板、同款多链接合并归类至「亚马逊竞品链接」与「1688链接」、保留书签批注到「备注」。
- **写入前确认门禁**：生成归并方案表并经用户确认后才执行 Notion 写入与书签移动。
- **跨平台安全脚本**：`scripts/bookmarks_tool.py` 仅使用 Python 3 标准库，支持 macOS / Windows / Linux；移动书签前自动检测浏览器是否运行并先做备份，避免数据被覆写。

## 可选本地默认配置（不入库）

如需记住个人常用浏览器 Profile、书签路径和默认 Notion 数据库，可复制 `templates/config.example.json` 到仓库外路径：

```text
~/.config/agent-secrets/bookmarks-to-notion/config.json
```

> 仓库内仅保存脱敏模板，切勿将真实数据库 ID、个人账号或本机绝对路径提交到 Git。

## 脚本命令行用法

```bash
# 1. 列出本机 Chromium 系浏览器 Profile 与书签文件夹
python3 scripts/bookmarks_tool.py list-folders

# 2. 导出指定书签文件夹（自动清洗 Amazon / 1688 链接）
python3 scripts/bookmarks_tool.py export --browser chrome --profile "Profile 1" --folder "选品文件夹/准备上"

# 3. 浏览器完全退出后，安全移动书签到归档文件夹（自动备份原文件）
python3 scripts/bookmarks_tool.py move --browser chrome --profile "Profile 1" --from-folder "选品文件夹/准备上" --to-folder "选品文件夹/已同步到 notion" --ids "101,102"
```

## 触发回归用例（参考）

| 示例请求 | 预期行为 |
| --- | --- |
| 把工作浏览器里「准备上」的书签整理同步到 Notion | 触发 `bookmarks-to-notion`，先检 Notion 登录态，确认来源与目标位置，生成归并方案待确认 |
| 帮我把今天的选品书签归档到 Notion 新品待确认 | 触发 `bookmarks-to-notion` |
| 帮我查一下我上周在浏览器里看过的一篇技术文章 | 不触发 `bookmarks-to-notion`（应交由 `web-access` 查历史） |
| 帮我把这份会议纪要整理成 Notion 文档 | 不触发 `bookmarks-to-notion`（应交由通用 Notion 技能） |
