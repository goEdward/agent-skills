# sync-skills

<a id="update"></a>
**首次安装前置检查**：先用实际版本输出确认 Python 3 可运行。Windows 依次试 `py -3`、`python3`、`python`，macOS 先试 `python3`。再查客户端自带解释器、Homebrew 或 `uv python find --offline --no-python-downloads`。没有可用解释器时，先按用户授权协助从 [Python 官方下载页](https://www.python.org/downloads/) 安装并验证，再运行根目录安装协议。按实际选择检查 Node.js 22+ 和 Excel 处理所需的 openpyxl，使用同一解释器复核依赖。涉及配对或登录时由用户操作。

**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/sync-skills`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `sync-skills`，严禁覆盖本地隐私配置”即可。

用于自检全局规则、校验规范、脱敏扫描并安全同步跨平台多 Agent 技能库到 GitHub 的独立 Skill。

参见[安装与恢复协议](../../README.md#install-policy)。普通用户安装联网规则无需启用本技能。维护者可通过 doctor 检查规则与配置，安装和卸载通过仓库 setup.py 完成。备份含本地数据，禁止上传。

## 适用范围与目录说明

| 子目录 / 文件 | 作用 | 读取方 |
| :--- | :--- | :--- |
| `SKILL.md` | 通用核心工作流（含首次运行全局规则自检） | Antigravity / Codex / Claude Code |
| `scripts/sync_tool.py` | 纯 Python 3 跨平台体检与同步脚本（自动定位所在仓库） | 所有平台（macOS / Windows） |
| `references/security-checklist.md` | Public 仓库二次语义审查清单 | 所有 Agent |
| `templates/config.example.env` | 本地隐私配置模板（复制后放到仓库外） | 人类配置参考 |
| `agents/antigravity/` | Antigravity 专属说明或未来覆盖入口 | Antigravity |
| `agents/codex/` | Codex 专属说明或未来覆盖入口 | Codex |
| `agents/claude/` | Claude Code 预留目录 | Claude Code |
| `platforms/mac/` | macOS 一键拉取辅助脚本（`pull-skills.command`，自动定位仓库） | macOS |
| `platforms/win/` | Windows 一键拉取辅助脚本（`pull-skills.ps1`，自动定位仓库） | Windows |

## 本地隐私配置（可选，强烈建议 Public 仓库启用）

将 `templates/config.example.env` 复制到仓库外部的固定路径：

- **macOS / Linux**：`~/.config/agent-secrets/sync-skills.env`
- **Windows**：`%USERPROFILE%\.config\agent-secrets\sync-skills.env`

在其中填写 `CUSTOM_REDACT_TERMS`（如你的真实姓名、本机用户名、公司/品牌/店铺敏感词），每次同步前脚本都会自动扫描拦截，且该文件绝不会进入 Git。

> **⚠️ 更新安全声明**：该文件位于仓库外部，`git pull` 与 `setup.py`（含 `--init-secrets`）**绝不会覆盖已存在的本地 `sync-skills.env`**。

## 快速命令参考

```bash
# 体检：检查 Antigravity / Codex 全局规则与本机挂载状态
python3 skills/sync-skills/scripts/sync_tool.py doctor

# 查看仓库状态
python3 skills/sync-skills/scripts/sync_tool.py status

# 仅检查本次变更的规范与隐私安全
python3 skills/sync-skills/scripts/sync_tool.py audit

# 扫描整个仓库
python3 skills/sync-skills/scripts/sync_tool.py audit --all

# 拉取远端更新并刷新本机挂载与全局规则
python3 skills/sync-skills/scripts/sync_tool.py pull --refresh-setup
```
