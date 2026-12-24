# amazon-st-search-terms

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/amazon-st-search-terms`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `amazon-st-search-terms`，严禁覆盖本地隐私配置”即可。

Amazon 后台 Search Terms（ST）生成与严格 250-byte 计数字节裁剪 Skill，一份源码同时适配 **Antigravity / Codex / Claude Code** 及 **macOS / Windows**。

## 触发方式

严格手动触发，仅在明确调用时运行：
- Antigravity / Claude Code：`/amazon-st-search-terms` 或点名使用 `amazon-st-search-terms`
- Codex：`$amazon-st-search-terms` 或点名使用 `amazon-st-search-terms`

## 依赖与测试

- `scripts/st_byte_fit.py` 仅使用 Python 3 标准库，支持 macOS/Linux（`python3`）与 Windows（`py -3` / `python`）。
- 隐私状态：**无本地私有配置或业务数据依赖**。
- 运行单元测试：
  ```bash
  python3 -m unittest discover -s tests
  ```

## 可选的商品卡协作

“$amazon-st-search-terms 用这张 Notion 卡的最新文案和我附的竞品词表生成 ST。” 确认后可只写回 ST 栏。 搭配 bookmarks-to-notion 的共享脚本，默认只读。未指定卡片时保持原有独立输入方式。

### 管道与规格

使用 UTF-8 管道，旧版 PowerShell 先设置 $OutputEncoding = [Text.UTF8Encoding]::new($false)。脚本拒绝无法解码的输入。小数、分数、螺纹规格等列入 specifications_for_review，人工核实等义写法后再使用，避免只保留部分数字。
