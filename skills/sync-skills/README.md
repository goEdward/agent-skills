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

<a id="ci-monitor"></a>
## 推送与 CI 监控

“推送技能更新”默认在确认上游提交后返回。“推送并等双端通过”使用 `commit-push --wait-ci`。“把普通应用上传 GitHub”不触发本技能。

- `audit --with-tests` 对本地工作区、暂存区、HEAD、上游及运行环境生成摘要。通过后在当前 Git 元数据目录写入一次性测试记录，10 分钟有效。CI、独立工作树、指纹不可用或代码变更时重新测试。隐私检查每次执行。测试组最多四组并发，同一技能内按原顺序运行。JSON 的 groupSeconds 在每组最后一项。
- 普通技能的清单仅改版本号时运行相关测试。新增、删除、无法解析或其他字段变化时全量测试。共享安装器、规则和同步工具变更仍触发全量测试。
- 默认对 GitHub 的 ci.yml 推送事件启动独立 Python 进程，使用 gh 每 30 秒按完整提交号查看一次，最多两小时。GitHub 明确记录 macOS 托管运行器未分配，且该作业没有执行步骤时，首轮自动重跑该作业一次。Git 元数据目录内的记录防止重复发起。测试失败、原因不明或已重跑过的运行进入终态。连续四次查询错误或超时也会结束。失败或无法确认时尝试本机桌面通知，不发送外部消息。通知需要系统允许，关闭设备或客户端清理子进程可能中断监控。
- 监控状态写入当前 Git 元数据目录的 `sync-ci-<完整SHA>.json`，包含更新时间、状态及可用的运行链接。长时间未更新可用 `gh run list --commit <完整SHA>` 复核。GitHub 排队和执行时间独立于本地推送耗时。

支持会话内定时调度的客户端（Antigravity、Codex 等）推送后默认自动在原会话跟进并回报双端终态，契约与各端原语映射见[推送后会话跟进契约](references/ci-followup.md)。不支持定时调度的客户端继续使用同一 GitHub 检查及桌面通知。

### 同步回执

新分支没有上游时，检查所有远程引用之外的提交，包含删除项。测试回执绑定本地 HEAD、索引、工作区和远程引用，设置上游后重新验证。首次推送用当前分支建立跟踪关系。

拉取成功后若挂载刷新失败，保留已更新的 Git 版本，按提示重试刷新。提交成功后若推送失败，先核对本地 SHA 和上游，再决定是否重试。后台启动成功表示 CI 待核实。缺少 gh、找不到运行或监控无法启动时返回非零值。前台等待要求两端作业均成功。仅根 README 变更时明确报告跳过。
