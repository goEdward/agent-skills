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

普通推送确认上游 SHA 后立即返回。默认只有本机 Python 进程检查 CI，不启动 AI 定时跟进。进程只调用 GitHub CLI 和系统通知，无需模型请求。“把普通应用上传 GitHub”不触发本技能。

| 请求 | 行为 |
| --- | --- |
| 推送技能更新 | 后台通知结果，当前会话立即返回 |
| 推送并跟进，完成后在这里告诉我 | 按[会话跟进约定](references/ci-followup.md)额外启用有时限的会话检查，可能消耗模型额度 |
| 推送并等双端通过 | `commit-push --wait-ci` 前台等待 |
| 查询当前状态 | 读取已记录的结果，按需一次性核实 GitHub 状态 |

- `audit --with-tests` 和 `audit --all --with-tests` 通过后生成一次性测试回执。相同工作区、索引、HEAD、上游和运行环境下，10 分钟内的下一次 `commit-push` 可复用。CI、链接工作树、自定义 `--test-base` 或无法确认快照时不生成回执。每次推送都重新扫描隐私。测试组最多四组并发，组内顺序执行。
- 普通技能的清单仅改版本号时运行相关测试。新增、删除、无法解析或其他字段变化时全量测试。共享安装器、规则和同步工具变更仍触发全量测试。
- 后台按完整 SHA 查询 GitHub 的 `ci.yml` 推送事件。同一 Git 元数据目录下，同一 SHA 同时只运行一个监控进程。立即查询一次，状态不变时依次等待 30、60、120 秒，之后保持 120 秒。进入新阶段时从 30 秒重新开始。连续四次查询失败或达到两小时上限即结束。
- 仅技能仓库的本机后台监控可以自动重跑。GitHub 必须在对应作业的失败注释中明确说明托管运行器未分配，且步骤列表为空。macOS 和 Windows 适用相同条件。单端符合时只重跑该作业，两端均符合且仅有这两个作业时合并为一个失败作业重跑请求。已通过的作业、代码错误、测试失败和原因不明的作业不重跑。
- 按同一运行的 GitHub 尝试编号计算，原始执行后最多三轮重试，两端共享。每次确认故障后分别等 1、5、15 分钟，手动重跑也计入尝试编号。同一仓库、分支和 SHA 的观察进程重启后沿用原截止时间、剩余退避及重跑确认时间，已有请求标记时不重复提交。等待期间写入 `retry_wait`、`retryNumber` 和 `retryAt`，不轮询。到时复核推送事件、提交、分支、运行和尝试编号，避免重复提交。两小时总预算不足时保留已确认的失败并结束。
- 按运行和尝试编号在 Git 元数据目录登记请求。提交后每 30 秒检查一次，最多等两分钟确认新尝试。请求结果未知时不重复提交。重试耗尽后按终态记录和通知。只有 macOS 和 Windows 均通过才报成功。前台等待、单次查询、会话定时任务和普通项目监控不自动重跑。
- 终态写入回执所列的 `sync-ci-<完整SHA>.json`，成功、失败、跳过或无法核实时尝试发送本机桌面通知。通知需要系统允许，设备离线或后台进程被清理可能导致中断。推送完成和 CI 通过分开报告。
- 多个独立仓库分别检查授权和待推差异。并行推送已就绪的仓库后，统一汇报各自结果。推送失败和 CI 未核实要区分，避免重复推送。

### 跨仓库失败提醒

推送确认后从本机读取至多三条历史提醒，按运行链接去重。其他项目无需联网查询，也不影响当前推送。只在用户私有会话中列出详细记录。技能仓库沿用专用后台监控，前台等待也会更新已核实结果，只有相同仓库、分支和工作流的后续双端通过才会清除提醒。状态文件和桌面通知保持独立。

仓库包含 [github-ci-notify](../github-ci-notify/README.md) 时，共用其本地 SQLite 记录。普通项目按该技能说明单独接入，禁止调用技能仓库的提交命令。未监控的推送不会自动补录。记录不随技能上传。

### 同步回执

新分支没有上游时，检查所有远程引用之外的提交，包含删除项。测试回执绑定本地 HEAD、索引、工作区和远程引用，设置上游后重新验证。首次推送用当前分支建立跟踪关系。

拉取成功后若挂载刷新失败，保留已更新的 Git 版本，按提示重试刷新。提交成功后若推送失败，先核对本地 SHA 和上游，再决定是否重试。后台启动成功表示 CI 待核实。缺少 gh、找不到运行或监控无法启动时返回非零值。前台等待要求两端作业均成功。仅根 README 变更时明确报告跳过。
