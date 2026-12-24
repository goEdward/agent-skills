# listing-generation

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/listing-generation`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `listing-generation`，严禁覆盖本地隐私配置”即可。

Amazon 美国站（US）与德国站（DE）Listing 生成与确定性校验 Skill（符合 2026-07-27 新标题与商品亮点规则），一份源码同时适配 **Antigravity / Codex / Claude Code** 及 **macOS / Windows**。

## 触发方式

严格手动触发，仅在明确调用时运行：
- Antigravity / Claude Code：`/listing-generation` 或点名使用 `listing-generation` skill
- Codex：`$listing-generation` 或点名使用 `listing-generation` skill

## 双语校验与确认

关键词变体应在输入的关键词候选或优先词中指定。原始证据、包装清单、待确认项和中英文各字段会一起检查。删除事实要同步删除译文，双语修改可写成 `A修改：A2 = Blue || 蓝色`。B 组启用仅填写已核实的完整编号。

## 依赖与校验

- 全部内置脚本（`scripts/*.py`）仅依赖 Python 3 标准库（零第三方包），支持 macOS/Linux（`python3`）和 Windows（`py -3 -X utf8`）。
- 隐私状态：**无本地私有配置或业务数据依赖**。
- Windows PowerShell 自检：`py -3 -B -X utf8 "<SKILL_DIR>\scripts\selftest.py"`。启动器缺失时按 [运行时说明](references/script_runtime.md) 探测。将占位符替换为实际挂载目录的绝对路径。
- macOS/Linux 自检：
  ```bash
  python3 -B -X utf8 "<SKILL_DIR>/scripts/selftest.py"
  ```

## 可选的商品卡协作

“$listing-generation 参考这张 Notion 卡片写美国站文案，先给我看。” 选定版本后可说“把这一版写入刚才那张卡片”。 搭配 bookmarks-to-notion 的共享脚本，默认只读。未指定卡片时保持原有独立输入方式。
