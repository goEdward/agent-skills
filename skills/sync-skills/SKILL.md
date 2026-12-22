---
name: sync-skills
description: 同步技能、将 Skill 更新上传 GitHub、从技能仓库拉取更新，或初始化和检查技能挂载与全局规则。仅用于技能仓库，单个技能的深度审计交给 skill-auditor。 Sync the skills repository, run privacy checks and tests, and verify mounts across agents and platforms.
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/sync-skills"
---

# sync-skills

默认只推送已授权的变更。确认上游 SHA 后立即汇报并结束，CI 交给本机后台脚本。默认不创建会话定时任务，不循环查进度。只有用户明确要求在对话中跟进结果时，才启用[会话跟进](references/ci-followup.md)。

运行 Python 脚本前先实测解释器版本。PATH 启动器不可用时，依次检查客户端随附的 Python、macOS Homebrew 和 `uv python find --offline --no-python-downloads`。用验证过的可执行文件绝对路径替代下文启动器，参数单独传递，脚本路径加引号。按实际任务检查所需模块。

更新本技能先读 [README](README.md#update)。

安全同步跨平台多 Agent 技能仓库到 GitHub 的标准工作流。

核心目标：**首次运行自动体检全局规则与运行环境；推送前自动完成规范校验、隐私安检（含真实 ASIN 与本地敏感词拦截）与单元测试门禁，经用户明确确认后再提交推送；拉取更新严禁覆盖任何本地隐私文件。**

## 编写规范与维护复核

跨设备维护开始前运行 `python3 <skill-dir>/scripts/sync_tool.py preflight`。若只落后，先快进更新再修改。若本机有改动或双方已分叉，保留现场，先核对差异。获取上游失败时注明未验证。

创建、修改、审计技能，或同步涉及技能变更时，先读[统一编写指南](references/skill-authoring-guide.md)。检查正反触发用例、手动调用限制和平台兼容性。按指南在满 90 天或重大版本变更时复核 [Codex](references/openai-codex.md) 与 [Antigravity、Gemini CLI](references/google-gemini.md) 的官方来源。区分静态检查与实际激活测试。

## 定位脚本与仓库（不依赖固定本机路径）

- 同步脚本位于本 Skill 目录下的 `scripts/sync_tool.py`（纯 Python 3 标准库，macOS / Windows 通用）。
- 仓库根目录 `<repo>` 自动动态解析（命令行 `--repo` > `~/.config/agent-secrets/sync-skills.env` 的 `SKILLS_REPO_DIR` > 从脚本位置向上查找 `.git`）。
- 所有自定义敏感词与本机路径配置只存放在 `~/.config/agent-secrets/sync-skills.env`（参见 `templates/config.example.env`），**绝不写入仓库内**。

## Step 0（首次与每次运行必检）：全局规则与环境自检

```bash
python3 <skill-dir>/scripts/sync_tool.py doctor
```
（Windows 下若无 `python3` 命令，使用 `py -3` 或 `python`。）

`doctor` 会联动 `<repo>/setup.py --maintainer --verify --json`，一次性检查：
1. **Antigravity 全局规则**：`~/.gemini/config/rules/skills-management.md` 是否已挂载；
2. **Codex 全局规则**：`~/.codex/AGENTS.md` 是否已包含受管的 `<!-- agent-skills:start --> ... <!-- agent-skills:end -->` 规则块；
3. **本机挂载与运行时依赖**：各 Skill 挂载是否有效、Python/Node/`openpyxl` 与本地隐私文件状态；
4. **本地脱敏配置提醒**：`~/.config/agent-secrets/sync-skills.env` 是否已配置自定义敏感词。

若检测到缺失全局规则或挂载未完成，告知用户并经同意后运行 `python3 <repo>/setup.py --maintainer` 自动补齐。

## 场景 A：推送本地 Skill 修改到 GitHub（默认流程）

严格按以下 6 步执行，**不得跳过安检或未经确认直接 `git push`**：

### Step 1：检查仓库状态
```bash
python3 <skill-dir>/scripts/sync_tool.py status
```
- 若工作区无任何变更且无未推送提交，直接告知用户仓库已是最新状态并结束。
- 先核对全部待推提交。若混有应留在本地的提交，从目标远端分支建立独立检出，只应用已授权的补丁，核对差异。后续审计与推送都显式指定同一 `--repo`，后台结束前保留该目录。
- 同时获准推送多个独立仓库时，分别确认范围并完成各自检查。用独立工作目录并行执行已就绪的推送，收齐各自退出码后一次汇报仓库、分支、SHA、链接和 CI 状态。不要把技能仓库命令用于普通应用。共用工作树、同一远端分支或相互依赖的操作串行执行。只重试需要处理的仓库。

### Step 2：运行自动化规范、隐私安检与测试门禁
```bash
python3 <skill-dir>/scripts/sync_tool.py audit --with-tests
```
检查项包括：
- 所有 `SKILL.md` frontmatter（`name` 匹配目录名、`description` 非空）及 `skill.manifest.json` 完整性（含 `repository` URL、模板存在性、`localSecretsTarget` 必须位于仓库外）；
- 禁止提交的文件模式（`.env`、私钥、本地临时文件等）；
- 高危密钥/Token、本机绝对路径、个人邮箱、非占位真实 Amazon ASIN、本地自定义敏感词及换行符；
- 本地与 Actions 按 Git 差异选测。根 README 仅审计，入口检查元数据、引用与挂载，脚本触发所属技能测试。Listing 追加合成案例，普通技能清单仅改版本时选测对应技能和入口。共享安装、规则、清单结构、同步工具和未知基线走全量。可手动触发 Actions 全测。

**若任一项阻断失败（exit code != 0）**：立即停止，列出具体文件与行号协助修复并重跑，直到全部通过。

### Step 3：AI 二次语义脱敏与四端一致性审查
阅读本次 `git diff`（及新增文件内容），对照 `references/security-checklist.md` 做两项必须复核：
1. **隐私脱敏复核**：是否混入真实店铺名、品牌内部词、客户资料、个人真实姓名、内部接口域名或私密业务 SOP？
2. **四端一致性复核（macOS / Windows × Antigravity / Codex）**：
   - 本次修复是否同时兼顾了 **macOS 与 Windows**（路径分隔、临时目录、进程生命周期、Python/Node 启动器、UTF-8 编码）？
   - 本次修复是否同时兼顾了 **Antigravity 与 Codex**（触发词 `/` 与 `$`、挂载路径、以及带 `agents/` 覆写层的双端对应文件是否同步修改）？
   - 若 `audit` 输出了 `[cross-agent-sync]`、`[cross-agent-leak]` 或 `[cross-os]` 告警，必须逐条核实并补齐另一端修复后再进入下一步。

### Step 4：向用户汇报并请求推送确认
汇报目标仓库、分支、变更范围和审计结果。用户已明确授权本次推送且范围一致时直接继续。尚未授权或范围扩大时先确认。

### Step 5：提交、检查上游并推送
获得确认后执行：

```bash
python3 <skill-dir>/scripts/sync_tool.py commit-push -m "<commit-message>"
```
- 每次推送都重新执行隐私检查。在同一检出目录运行的 `audit --with-tests` 和 `audit --all --with-tests` 均可生成一次性测试回执。快照不变时 10 分钟内复用一次，失效时自动重测。禁止用 `--skip-tests` 提速。
- 若上游有新提交或出现分叉，严禁 `--force`，停止并协助合并；
- 如涉及新增/删除 Skill、规则变更或 `agents/<agent>/SKILL.md` 变更，运行 `python3 <repo>/setup.py --maintainer` 刷新本机挂载。

### Step 6 推送回执与 CI

推送确认后，脚本只读一次本机跨项目 CI 记录。若有历史异常，单独附一行仓库、分支、短 SHA 和运行链接，说明是上次观察结果。同批多个推送按链接去重。共享对话只报数量。不要联网追查其他项目、阻塞当前推送或在未获授权时修复。技能仓库已有专用后台进程，不再启动普通项目监控。

| 用户要求 | 执行方式 |
| --- | --- |
| “推送”“同步技能到 GitHub” | 默认执行 `commit-push`。确认上游后立即回复提交链接和后台监控状态，结束本轮。不要追加前台等待、定时任务或重复查询。 |
| “推送并跟进”“完成后在这里告诉我” | 仍使用后台脚本。仅在用户明确要求会话跟进时，按[跟进约定](references/ci-followup.md)设置一次有截止时间的跟进。 |
| “推送并等双端通过” | 加 `--wait-ci` 前台等待，不另开后台监控或会话定时任务。 |
| “现在 CI 怎么样” | 只查本次 SHA 一次。先读回执中的本地状态，缺失或过期时再查一次对应运行。 |

只改根 README 时跳过监控。已确认推送、监控启动、双端通过分别报告。缺少 gh 或后台启动失败时给出 Actions 链接和核验缺口，禁止为此再次推送。成功与异常均由[本机监控](README.md#ci-monitor)尝试通知。只有后台脚本可对已确认未分配托管运行器、未执行任何步骤的 macOS 或 Windows 作业自动重试。同一运行最多重试三轮，分别等待 1、5、15 分钟，计入两小时上限。代码或测试失败不重跑。不要在会话中补发重试请求。再次推送修复须获确认。

## 安装与更新模式

安装或更新前读仓库根 README 的安装协议，确认已有客户端、模式和选择范围。普通用户无需安装本维护技能即可使用联网规则。普通模式不改 Codex 的描述开关。维护者模式先预览并备份，保留手动调用限制。使用相同参数加 `--verify --json` 核对受管区、各端规则、调用策略及配置提示，实际触发另测。备份只留在本机。
下方自动刷新使用 `setup.py --refresh-installed` 保留各端已装范围和规则偏好。单项使用 `pull` 后按根 README 预览并执行 `setup.py --update NAME`。业务验收见 [双端回归用例](references/business-regression.md)。

## 场景 B：从 GitHub 拉取最新 Skill 到本机（严禁覆盖本地隐私文件）

```bash
python3 <skill-dir>/scripts/sync_tool.py pull --refresh-setup
```
- 安全执行 `git pull --ff-only`（工作区须干净）（遇 TLS/HTTP2 抖动自动回退 HTTP/1.1）并刷新本机挂载；
- **绝不覆盖** `~/.config/agent-secrets/**` 和 `~/.web-access/**` 中任何已存在的本地隐私文件；
- 若本次拉取更新了任意 Skill 的 `templates/`，脚本会自动列出变更模板提醒用户对照补充新字段。

## 场景 C：全仓库体检与全量测试

```bash
python3 <skill-dir>/scripts/sync_tool.py audit --all --with-tests
```
