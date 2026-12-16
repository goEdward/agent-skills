---
name: skill-auditor
description: >-
  Manually selected only. Use ONLY when the user explicitly invokes /skill-auditor,
  $skill-auditor, or skill-auditor to audit, inspect, or incrementally fix skills in
  the agent-skills repository (large scripts via AST blocks, multi-rule docs via pair
  mapping, cross-platform/cross-agent compatibility, and hash-tracked audit ledger)
  with strict token/quota control. Never invoke implicitly.
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/skill-auditor"
---

# Skill Auditor（省额度 · 切片式 Skill 巡检与定向修复）

运行 Python 脚本前先实测解释器版本。PATH 启动器不可用时，依次检查客户端随附的 Python、macOS Homebrew 和 `uv python find --offline --no-python-downloads`。用验证过的可执行文件绝对路径替代下文启动器，参数单独传递，脚本路径加引号。按实际任务检查所需模块。

更新本技能先读 [README](README.md#update)。

面向仓库维护者的手动质量审查工具。通过 **「0 Token 脚本摸底 → 用户点单（切片 × 预算）→ 只读证据表 → 点名最小修复 → 哈希账本存档」** 严格防止 AI 发散、控制额度消耗，并支持跨 macOS / Windows 续修。

> 详细评判标准、P0/P1 红线与规则文件 6 类缺陷定义见 [references/audit-rubric.md](references/audit-rubric.md)。

## 4 条不可违背的硬约束

1. **先脚本摸底，严禁盲读全库或万行大脚本**：未运行 `scripts/auditor.py` 之前，禁止批量读取整个 Skill 或通读 >500 行脚本。
2. **默认只读**：审查阶段严禁修改任何文件；必须先输出编号证据表，仅修复用户明确点名的编号。
3. **禁止 P2 审美凑数 & 无证据不输出**：只报告 `P0`（会报错/数据错/静默失效/泄露）与 `P1`（明确隐患/规则冲突/跨端盲区）；每条必须附 `文件:行号` + `触发条件与后果` + `最小修复方案`。
4. **单次深度审查只锁定 1 个 Skill**（`overview` 零成本总览除外），且所有修复必须同时兼容 **macOS / Windows × Antigravity / Codex** 四端。

---

## 标准 4 步执行流程

### Step 1：0 Token 脚本摸底（按需只跑摘要）

优先用 Python 3 运行本 Skill 目录 `<skill-dir>` 下的 `scripts/auditor.py`（macOS/Linux 用 `python3`，Windows 用 `py -3` 或 `python`；支持从任意工作区或受管挂载目录运行并自动定位真实仓库 `<repo>`；若当前已在仓库根目录也可直接用 `skills/skill-auditor/scripts/auditor.py`）：

- **用户未指定目标 Skill**：先运行全库总览（含触发模式 `manual`/`auto`、体积、L1 告警、跨 Skill 触发词撞车预警与账本覆盖率），请用户挑 1 个 Skill：
  ```bash
  python3 <skill-dir>/scripts/auditor.py overview
  ```
- **已指定目标 `<skill>`**：运行单 Skill 地图（L1 死链/孤儿规则/参数漂移/账本 `fresh`/`stale`/延后待办）：
  ```bash
  python3 <skill-dir>/scripts/auditor.py map <skill>
  ```
- **若该 Skill 含大脚本（>400 行）或用户关注脚本**：按函数边界切块并拉取高危热点雷达（吞异常、超长函数、深层嵌套、未入测试函数）：
  ```bash
  python3 <skill-dir>/scripts/auditor.py outline <skill> scripts/<example_script.py>
  ```
- **若该 Skill 含多份规则文件（≥2 份）或用户关注提示词/规则**：拉取规则标题树、估算 Token、指令明确度（强/弱约束词占比 `dir=` 与 `[vague?]`）、孤儿/死链与推荐两两冲突对：
  ```bash
  python3 <skill-dir>/scripts/auditor.py rules-map <skill>
  ```

### Step 2：递交精简菜单，由用户选「切片 + 预算档」

把 Step 1 摘要压成紧凑菜单（自动标注 `fresh` 已审可跳过、`stale` 代码已改需复审、`deferred` 历史待办），**停下来等待用户选择**（若用户首轮指令已明确指定方向/块/档位则直接进 Step 3）：

- **6 个通用审查方向（Lenses）**：
  - `D1` 文实一致（文档命令/参数/阈值 ↔ 脚本/JSON）
  - `D2` 四端兼容（Win/Mac × Antigravity/Codex 路径、编码、覆写漂移）
  - `D3` 边界容错（入口校验、异常吞错、缺依赖/断网降级）
  - `D4` 隐私安全（防泄露、防覆盖本地密钥、输入/命令注入）
  - `D5` 核心逻辑（仅深挖用户指定的 1 个子模块或业务规则）
  - `D6` 触发与瘦身（`description` 边界、`SKILL.md` 冗余下沉）
- **专项切片选项**：
  - **大脚本块**：选 `outline` 列出的 1～3 个块（如 `scripts/<example_script.py>:B3`，优先挑 `hotspots > 0` 或 `stale`）
  - **规则文档**：选「单份精审」（1 份规则 + 对应代码片段）或「两两查冲突」（1～2 组推荐 Pair，如 `SKILL.md <-> references/<example_rule.md>`）
- **3 个预算档位**：
  - **省流档（Quick）**：1 个方向或 1 个块/1 组规则对，仅读目标片段，只出报告不改代码；
  - **标准档（Standard）**：1～2 个切片，出报告 + 修用户勾选的核心项并跑对应单测；
  - **深度档（Deep）**：2～3 个切片或跨块深挖，修完跑全套单测并可衔接 `/sync-skills` 推送验证双系统 CI。

### Step 3：切片只读审查 → 输出编号证据表

严格读取 [references/audit-rubric.md](references/audit-rubric.md) 中对应维度的检查项，**只读用户选中的文件行段/规则对**，输出固定结构报告：

| 编号 | 级别 | 位置（`文件:行号`） | 触发条件与真实后果 | 最小修复方案 |
| :--- | :---: | :--- | :--- | :--- |
| `#1` | `P0` / `P1` | `path:L12-L34` | 具体场景下如何报错/失真/冲突 | 精准改动点（含四端联动） |

- 若本次切片未发现任何 P0/P1 问题，直接明确结论「本切片通过，无 P0/P1 缺陷」，绝不凑数。
- 若发现看似非常规但属于刻意设计的写法（如兼容兜底、核心红线复述），单列 1～2 行「确认保留（No-Op）」说明不动刀的理由，防止过度修改。
- 询问用户：**要修复哪些编号？其余是否记为延后待办（`deferred`）？**

### Step 4：点名最小修复 + 测试验证 + 哈希账本存档

1. **仅修用户确认的编号**：遵循最小改动原则，同步检查并保持 **macOS / Windows × Antigravity / Codex** 四端一致；严禁顺手重构无关代码。
2. **跑对应测试验证**：运行目标 Skill 的测试套件（或 `python3 <repo>/skills/sync-skills/scripts/sync_tool.py test --skill <skill>`），确保修复全绿且无新增回归。
3. **更新哈希账本（`ledger.json`）**：对本次已审切片与延后项执行记账（**严禁在任何参数中写入真实路径、账号、ASIN、邮箱或密钥**，脚本内置隐私硬拦截；`clean`/`fixed` 记录必须提供存在的仓库相对 `--files`）：
   ```bash
   # 记录通过或已修复的切片（支持 kind: lens | script-block | rule-file | rule-pair）
   python3 <skill-dir>/scripts/auditor.py ledger record \
     --skill <skill> --kind script-block --target scripts/<example.py>:B1 \
     --status fixed --files skills/<skill>/scripts/<example.py> --lines 1-480 \
     --note "Brief strictly technical summary"

   # 记录延后项
   python3 <skill-dir>/scripts/auditor.py ledger record \
     --skill <skill> --kind lens --target D3 --status deferred --severity P1 \
     --files skills/<skill>/scripts/<example.py> --note "Brief technical follow-up"

   # 历史延后项修完后关闭
   python3 <skill-dir>/scripts/auditor.py ledger resolve --skill <skill> --id D-1
   ```
4. **同步收口**：询问用户是否调用 `/sync-skills`（或 `$sync-skills`）运行全量隐私安检、提交推送并验证真 macOS + 真 Windows 双系统 CI；未经确认不自动 `git push`。
