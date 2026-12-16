# AGENTS.md — 仓库开发与维护契约

本仓库为**跨平台（macOS / Windows）、多 Agent（Antigravity / Codex / Claude Code）**共用的公开 Skill 仓库。任何 AI Agent 在本仓库中新增、修改或同步 Skill 时，必须遵守以下规则：

## 1. GitHub 仓库规范目录（严禁写死固定本地克隆路径）

- 仓库根目录结构：
  - `rules/*.md`：维护者规则模板。Antigravity 分文件安装，Codex 合并至受管区。普通安装的联网规则来自 web-access 客户端层。
  - `skills/<skill-name>/`：每个 Skill 一个独立大目录（小写 kebab-case）
  - `setup.py`：跨平台一键挂载器，通过自身位置动态定位 `<repo>`，不依赖固定本机目录
- 每个 Skill 目录默认包含以下子结构（不使用的子目录放 `.gitkeep` 占位）：
  - `SKILL.md`：通用版主入口（所有 Agent 默认加载）
  - `README.md`：人类可读文档（说明用途、多平台用法、本地隐私配置）
  - `skill.manifest.json`：元信息清单
  - `scripts/`：跨平台脚本（优先 Python 3 标准库或 Node.js，禁止写死单系统路径）
  - `references/`：参考资料
  - `templates/`：配置模板（如 `config.example.env`）
  - `agents/{antigravity,codex,claude}/`：仅当某个 Agent 必须有差异化指令时，才在对应子目录中放置专属 `SKILL.md`
  - `platforms/{mac,win}/`：仅当需要系统专属辅助脚本或说明时使用

## 2. 跨 Agent / 跨系统编写与同步修复规范

- **一处问题，四端同步修复（macOS / Windows × Antigravity / Codex）**：修复任何 Skill 问题或新增能力时，必须同时评估并修复 macOS 与 Windows、Antigravity 与 Codex 两端，禁止只修当前正在使用的那台电脑或那一个客户端。
- **双端覆写层成对核查**：凡修改带 `agents/<agent>/` 覆写层的 Skill（如 `web-access`），改动通用 `SKILL.md` / `references/*` 或任一客户端覆写文件时，必须逐一核对另一客户端对应文件是否需要同步更新，避免双端漂移。
- **Frontmatter 必填**：每个 `SKILL.md` 顶部必须包含 YAML frontmatter，且 `name` 必须与 `<skill-name>` 目录名完全一致，`description` 不能为空。
- **工具无关表述**：通用 `SKILL.md` 正文只描述目标与命令（例如 `python3 scripts/foo.py`），不硬编码特定 Agent 的私有工具名（私有路由仅放在 `agents/<agent>/`）。
- **路径与系统无关**：脚本中必须通过 `Path(__file__).resolve()` 定位仓库，通过 `pathlib.Path.home()` / `os.tmpdir()` 定位目录，严禁硬编码 `/Users/<username>/`、`C:\Users\<username>\` 或未做平台判断的单系统命令（如 `open -a`、`pbcopy`、`powershell.exe`）。
- **行尾符**：保持 LF 换行符（`.ps1` / `.bat` / `.cmd` 除外）。

## 3. Public 仓库安全底线

- **绝不提交任何隐私信息**：包括 API Key、Token、Cookie、个人邮箱、本机绝对路径、客户/店铺/公司内部信息。
- **隐私物理隔离**：本地隐私配置统一放在仓库外部（如 `~/.config/agent-secrets/<skill-name>/...`、`~/.web-access/config.env`），仓库内只放 `templates/` 模板。
- **更新严禁覆盖本地隐私文件**：无论是用户拉取更新，还是 AI 协助安装/升级本仓库，**严禁删除、清空或用 `templates/` 覆盖任何已存在的仓库外本地隐私/配置文件**；仅在文件不存在时允许从模板初始化（`setup.py --init-secrets`）。
- **推送前必须安检**：任何推送到 GitHub 的操作，必须先运行 `sync_tool.py doctor` 和 `sync_tool.py audit`，向用户展示变更清单与确认结果后才能执行 `git push`。

## 4. 新增或删除 Skill 后的挂载刷新

- 新增、重命名或删除 Skill，或更新 `rules/*.md` 或客户端覆盖层 后，维护者运行 `python3 <repo>/setup.py --maintainer` 刷新本机 Antigravity / Codex 挂载与同步规则（普通使用者默认运行 `python3 <repo>/setup.py` 即可，不装维护者同步规则）。

## 5. 代用户安装和更新

更新已有安装先执行 [统一更新协议](README.md#update-protocol)，首次安装读 [README 安装协议](README.md#install-policy)，明确客户端、已有安装模式、技能范围和全局变更。按相同参数运行预览、安装和验证。普通安装只带所选技能的规则，不得为了启用联网路由切换维护者模式。保留用户的手动调用限制及隐私配置，禁止把其他客户端的规则复制到 Gemini CLI。检查备份和冲突，并区分结构验证与新会话的实际触发结果。

修改前执行 `python3 skills/sync-skills/scripts/sync_tool.py preflight` 查看上游差异。本地落后时先快进更新，有未提交改动或分叉时保护现场并核对。网络失败时标明远端未验证。

首次安装及更新时，按 README 的启动脚本和依赖检查步骤，检查仓库验收报告中的运行时、配置和可选插件或 MCP 状态。按 README 对应步骤，在用户授权范围内协助补齐并验收。将安装与依赖引导维护在安装协议中，Skill 入口保留实际使用流程。对 Browser MCP 区分注册、启动、配对和客户端网页实测。
