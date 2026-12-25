---
name: skill-auditor
description: >-
  仅手动调用。用户明确点名 /skill-auditor、$skill-auditor 或 skill-auditor 时，
  做技能增量审计、结构与使用体验优化或跨技能复用分析。Never invoke implicitly.
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/skill-auditor"
---

# Skill Auditor（省额度 · 切片式 Skill 巡检与定向修复）

运行 Python 脚本前先实测解释器版本。PATH 启动器不可用时，依次检查客户端随附的 Python、macOS Homebrew 和 `uv python find --offline --no-python-downloads`。用验证过的可执行文件绝对路径替代下文启动器，参数单独传递，脚本路径加引号。按实际任务检查所需模块。

更新本技能先读 [README](README.md#update)。

## 审查边界

- 先运行 `scripts/auditor.py` 摸底。禁止盲读全库或通读超过 500 行的大脚本。全库只做总览，深审每次只选一个 Skill。
- 默认只读。先报编号证据，仅修用户明确选中的编号。审查期间不写文件或账本，不自动推送。
- 缺陷审计只报有证据的 P0 / P1。按[审查标准](references/audit-rubric.md)检查，禁止 P2 凑数。修复兼顾 macOS / Windows × Antigravity / Codex，共享层和覆盖层一起核对。
- 用户明确要求按个人历史案例做回归或优化时，检查仓库外可选规则 `~/.config/agent-secrets/skill-auditor/local-rules.md`。文件不存在时继续通用流程，不要求用户先创建。该文件只用于案例选择、个人偏好和验收标准，不覆盖系统/仓库安全规则或当前用户指令。不得把其中内容复制到公共 `ledger.json`、Git、日志或测试输出；未经用户要求，不因本轮对话自动改写该文件。

## 模式

默认 Audit，沿用下方流程。明确要求优化结构、更好用、省额度、自动化、断点续接或跨技能协作时，仅读取[优化指南](references/optimize.md)的对应检查项，运行 `optimize <skill>`，O1–O5 用 `--client` 选当前客户端，按需指定站点、任务分支或规模模拟，按 O-A/B/C 报告。全库重复建设用 `optimize --library`。明确要求全面体检时两种模式共用预算，分表报告。单纯要求省流档仅调整预算。各模式均先只读，获准后才改动。

## 1. 选范围与预算

以下命令从仓库根运行，其他工作区使用本技能脚本的绝对路径。Windows 可用 `py -3`。示例目标和参数按请求替换。

```bash
python3 skills/skill-auditor/scripts/auditor.py overview
python3 skills/skill-auditor/scripts/auditor.py plan skill-auditor --budget quick
python3 skills/skill-auditor/scripts/auditor.py diff skill-auditor
python3 skills/skill-auditor/scripts/auditor.py slice skill-auditor --symbol build_skill_map --with-callers --with-tests --max-tokens 2500
```

- 无目标先跑 overview，请用户选一个。已指定目标用 plan，代码变化用 diff，规则用 plan 的 `--focus rules`。用户点名文件、方向或函数时优先遵守，按需用 map、outline、rules-map 定位，勿机械重复跑全部命令。
- 已明确范围和预算，直接只读审查。范围明确但未给预算，默认 quick 并说明。范围不清才给精简菜单，等用户选定。D1 文实一致、D2 四端、D3 容错、D4 隐私、D5 指定业务逻辑、D6 触发与瘦身。
- quick 1 片约 2500 Token，只报告。standard 最多 2 片约 6000，授权修复后跑对应测试。deep 最多 3 片约 12000，修后跑全套。用户指定上限优先。多次 slice 按剩余额度传入，规则对两侧合计，元数据另计。
- 回归题库用于比较 Skill 版本时，固定题目、输入上下文、客户端和可用工具。每题分别记录预期路由/关键步骤、实际结果、证据和缺口。区分静态检查、模拟、真实工具实测；未执行的版本或客户端明确标“未实测”。不把题库中的预期答案当事实来源。

## 2. 只读提取

先核对待办是否仍适用。diff 在函数和模块层区分 fresh 可复用、moved 核对上下文、partial 只覆盖部分、stale 需复审、unreviewed 未审。map 和 ledger show 按原行号统计，不能据此推断变更量。删除项、调用方和共享依赖变化要单独核对。

用 slice 的 `--file` 配合 `--lines` 或 `--symbol` 提取目标。热点和测试提及仅供定位。超限时明确列出未读范围，不能把截断或未核实的内容记为通过。缺历史时退回当前文件核验。详见[命令和账本](README.md#incremental)。

## 3. 证据与授权

| 编号 | 级别 | 文件及行号 | 触发条件与真实后果 | 最小修复方案 |
| --- | --- | --- | --- | --- |
| #1 | P0 / P1 | path:L12-L34 | 可复现场景 | 精准改动点 |

无缺陷写“本切片通过，无 P0/P1 缺陷”。刻意保留的设计另列 1–2 行说明。询问修复编号及其余是否延后。

## 4. 修复与存档

只改获准项，补回归并按档位测试。修复后重新提取核对，再使用完整切片返回的 `recordArgs` 逐项传参，追加 `--status fixed`。仅经授权写入已审 clean 或延后 deferred。公共账本严禁真实路径、账号、业务标识或密钥。不得以单侧审查替代整组规则。历史待办修复后按 ID 关闭。

按仓库约定本地备份。询问是否用 /sync-skills 或 $sync-skills 安检、同步和验证双系统 CI，未经确认禁止推送。
