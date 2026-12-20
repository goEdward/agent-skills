# Skill Auditor 评判标准与切片细则（Audit Rubric）

本文件定义 `skill-auditor` 在 Step 3 只读审查阶段必须遵守的红线、6 大方向细则、大脚本块审查清单、多规则文档 6 类缺陷标准，以及公共仓库账本脱敏规范。

---

## 1. 严重级别红线（P0 / P1；严禁 P2）

| 级别 | 定义 | 典型例子 |
| :--- | :--- | :--- |
| **`P0`（阻断/致命）** | 正常使用或常见边界下会**直接报错崩溃、输出错误数据/结论、静默失效、破坏用户隐私或覆盖本地配置** | 脚本运行抛未捕获异常；文档写错参数名导致命令失败；误覆盖 `~/.config/agent-secrets/`；泄露敏感信息；两条硬规则直接矛盾导致主流程不可执行 |
| **`P1`（真实隐患）** | 特定平台/客户端/边界条件下会退化、失效、行为漂移或显著浪费 Token | 仅适配 macOS 缺 Windows 分支；改了共享层忘了同步另一 Agent 覆写层；孤儿规则文件从未被引用；宽泛 `except Exception: pass` 吞掉真实故障；两条规则缺少冲突优先级；关键分支缺少单元测试 |
| **`P2`（禁止输出）** | 仅涉及文风偏好、注释多少、变量命名审美、无实质收益的重构 | “建议措辞更优雅”“函数可以拆得更漂亮”“建议多写注释” — **一律不准出现在报告中** |

**证据硬门槛**：无法给出 `精确文件:行号` + `具体触发条件与后果` + `最小修复方案` 的猜测，一律不输出。

**刻意不改动裁决（Intentional No-Op）**：审查时若遇到看似反常规、但明确属于设计意图的写法（例如：对话引导型 Skill 刻意使用温和语气、跨系统兼容兜底分支、或核心安全红线为了抗遗忘而保留的简短复述），**禁止机械套模板强行改写**；在报告末尾以 1～2 行列出「确认保留（No-Op）：位置 + 保留理由」，防止“修出新 Bug”。

---

## 2. 六大通用审查方向（Lenses `D1`–`D6`）

### `D1` 文实一致（Docs vs Code / Policy）
- `SKILL.md` 和 `references/*.md` 中给出的命令、子命令、CLI 参数名、默认值、输出文件路径/JSON 字段名，是否与 `scripts/` 和配置 JSON 完全一致。
- 文档宣称的阈值（字节数、字符数、超时秒数、行数限制、退出码）是否与脚本内常量一致。
- 引用路径（脚本、参考文档、模板、平台辅助脚本）是否全部真实存在。

### `D2` 四端兼容（macOS / Windows × Antigravity / Codex）
- **操作系统维度**：文件路径是否使用 `pathlib.Path` / `path.join`（禁止拼接 `/` 或硬编码 `/tmp/`）；Windows 控制台与子进程是否保证 UTF-8（避免 GBK 乱码）；子进程启动器/信号（`SIGTERM`、`mklink /J`、PowerShell 转义、ESM `file://` URL）是否双平台兼容；非 `.ps1/.bat/.cmd` 文件是否保持 LF。
- **Agent 客户端维度**：共享 `SKILL.md` 是否误混入单端专有工具名或单端配置目录；存在 `agents/<client>/` 覆写层时，改动共享层后各端覆写是否同步、行为是否等价；手动触发 Skill 是否在 `agents/openai.yaml` 同步设置 `allow_implicit_invocation: false`。

### `D3` 边界容错（Edge Cases & Fault Tolerance）
- 空文件、空目录、缺失列、损坏 CSV/Excel/JSON、非法 UTF-8、断网或超时、缺少可选依赖（如 `openpyxl`、`sqlite3`）时，是否返回清晰结构化提示而非裸 Traceback 或静默产错。
- 重点核查 `outline` 标出的吞异常点（`except Exception: pass`、空 `catch {}`）：吞错后下游是否误把脏状态当成功。
- 原子写入（写 `.tmp` 再 `replace`）、锁/状态文件残留（如进程被强杀后陈旧 PID 文件）是否具备自愈能力。

### `D4` 隐私安全（Privacy & Safety）
- 是否可能将用户隐私、业务数据、密钥、真实用户名路径或非脱敏 URL 写入 Git 仓库目录或日志。
- 安装/更新/初始化逻辑是否严格遵守「绝不覆盖已有本地隐私文件」红线。
- 外部输入拼接进 Shell、SQL、正则表达式、文件路径（目录穿越 `../`）或远程 URL 时是否做转义与校验。

### `D5` 核心逻辑（Core Algorithm / Domain Rules）
- **严禁通篇泛查**：只针对用户指定的 1 个子模块或 1 条业务规则（如广告否定词判定、字节预算裁剪、标题去重、浏览器 Profile 选择）逐行核对边界条件、排序稳定性、四舍五入/除零与单测覆盖。

### `D6` 触发与瘦身（Triggering, Novelty & Token Hygiene）
- **触发边界与跨 Skill 撞车（Action-at-a-Distance）**：结合 `auditor.py overview` 输出的 `Cross-Skill Trigger Overlaps`，核查 `description` 是否存在隐式抢触发风险（尤其是 `HIGH` 的 `auto/auto` 与 `MEDIUM` 的 `manual/auto` 重叠）；手动专用 Skill 是否同时在 `description` 与 `agents/openai.yaml` 禁止隐式触发。
- **新颖度（Novelty / 废话常识剔除）**：检查规则文件是否存在大段仅复述通用编程/写作常识（模型原本就知道、无本项目专有约束或流程）的低信息密度段落，白白消耗上下文 Token。
- **指令明确度与体积瘦身**：结合 `rules-map` 的 `dir=`（强/弱指令词占比，`[vague?]`）与 `[code=XX%]` 提示，排查 `SKILL.md` 过长（>180 行）或内嵌大段模板代码是否可下沉到 `references/` / `scripts/`。

---

## 3. 大脚本 Block 深度审查清单（配合 `outline`）

当用户选中某脚本的 1～3 个 Block（通常 300–650 行）时，只读取该行范围（以及被调用的关键签名）：
1. **先看该 Block 内的热点红点**：优先逐个验证 `swallowed-exception` / `empty-catch`、`long-function`、`deep-nesting`、`todo-marker`。
2. **数据流与边界**：检查该块内所有外部输入、空值/零值/除零、类型假设、边界下标、正则极端输入。
3. **测试缺口**：对照 `untestedFunctionsSample`，结合间接调用和集成测试确认真实缺口，名称未提及不等于没有覆盖；若发现真实 Bug，修复时必须补齐对应最小回归单测。
4. **禁止跨块发散**：若发现线索指向其他未选中的 Block，仅在报告末尾注明「延伸线索：建议下次审 `scripts/<example.py>:B#`」，不擅自展开通读。

---

## 4. 多规则文档（Markdown / Prompt）的 6 类核心缺陷（配合 `rules-map`）

针对「单份精审」或「两两配对查冲突（Pair `A <-> B`）」，专门核查以下 6 类问题：

1. **规则互相打架（Contradiction）**：同一约束在 `SKILL.md` 与 `references/*.md`（或两份参考规则、或共享版与客户端覆写版）之间给出矛盾要求（如一处要求“必须输出 X”，另一处要求“严禁包含 X”，或阈值不一致）。
2. **孤儿规则 / 死链（Orphan / Broken Ref）**：`references/` 下的文档未被 `SKILL.md` 或任何主流程引用（动态按需目录如 `site-patterns/` 除外），导致模型永远不会加载；或相对路径/文件名拼写错误。
3. **文实脱节（Doc-Code Drift）**：规则文档里引用的脚本名、CLI 参数、JSON 字段、校验规则与实际脚本实现不符。
4. **缺冲突优先级（Missing Precedence）**：两条硬约束可能同时触发时（如“必须保留某关键词” vs “严禁超过最大字符/字节数”），文档未声明谁让步，导致模型执行结果随机波动。
5. **跨文件重复稀释与低新颖度冗余（Redundancy & Low Novelty）**：大段完全相同的约束在 2～3 个文档中重复粘贴（易在未来只改一处引发漂移），或大段复述模型本就知道的通用常识，白烧上下文 Token 并稀释真正红线的注意力（除关键安全红线的简短兜底提醒外，建议收敛为单一事实源 Single Source of Truth + 短引用）。
6. **约束含糊（Low Directive Specificity）**：核心硬规则却大量使用“可以/建议/尽量/`may`/`consider`”等弱建议措辞（`rules-map` 标出 `[vague?]`），导致模型执行稳定性差。

---

## 5. 巡检账本（`ledger.json`）公共仓库脱敏规范

`skills/skill-auditor/ledger.json` 会随仓库同步到公共 GitHub，用于跨设备（macOS / Windows）续修与哈希防重检：
- **允许写入**：Skill 名、审查类型（`lens`/`script-block`/`rule-file`/`rule-pair`）、目标标识、仓库相对路径、行号范围、顶层符号名、12 位 SHA-256 哈希、已校验的 Git 提交号、日期（UTC `YYYY-MM-DD`）、纯技术简述（如 `"Fixed UTF-8 decode on Windows subprocess"`）。
- **严禁写入**：任何个人路径、真实用户名、真实邮箱、API Key/Token、真实商品 ASIN/SKU/店铺名或业务报表内容（`auditor.py ledger record` 会拦截常见敏感模式，仍需人工脱敏）。
