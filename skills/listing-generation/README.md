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

## 依赖与校验

- 全部内置脚本（`scripts/*.py`）仅依赖 Python 3 标准库（零第三方包），支持 macOS/Linux（`python3`）和 Windows（`py -3 -X utf8`）。
- 隐私状态：**无本地私有配置或业务数据依赖**。
- Windows PowerShell 自检：`py -3 -X utf8 "<SKILL_DIR>\scripts\selftest.py"`。启动器缺失时按 [运行时说明](references/script_runtime.md) 探测。将占位符替换为实际挂载目录的绝对路径。
- macOS/Linux 自检：
  ```bash
  python3 -X utf8 "<SKILL_DIR>/scripts/selftest.py"
  ```
