# skill-auditor

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **来源仓库**：[https://github.com/goEdward/agent-skills](https://github.com/goEdward/agent-skills)（`skills/skill-auditor`）  
> **适用对象**：仅限仓库维护者（Maintainer-only），默认不包含在普通使用者安装中，且仅支持**手动显式触发**（`/skill-auditor` / `$skill-auditor`）。

面向跨平台多 Skill 仓库的**省额度、防发散、切片式**质量巡检与增量修复工具：

- **本地脚本摸底**：先通过纯 Python 标准库脚本 `scripts/auditor.py` 生成全库总览（含**跨 Skill 触发词撞车预警**）、单 Skill 地图、大脚本 AST 分块目录 + 热点雷达、规则文档标题树 + **强/弱指令明确度（`dir=` / `[vague?]`）** + 孤儿/死链/冲突对建议，再由用户按剩余额度选择本次只审哪一小块。
- **严格两阶段 + 刻意不改动原则**：缺陷审计默认只读，仅输出带 `文件:行号` 证据的 `P0`/`P1` 编号表（禁止 P2 审美凑数，支持「刻意不改动 No-Op」裁决与低新颖度废话剔除）；仅修复用户点名的编号，且保持 macOS / Windows × Antigravity / Codex 四端一致。
- **跨设备哈希存档**：通过仓库内纯技术账本 `ledger.json` 记录已审切片的 SHA-256 内容哈希——代码/文档未改动时显示 `fresh`（跳过不重复花额度），一旦改动自动标 `stale`（提醒复审），并追踪延后待办项。

---

## 场景与规模（2.2）

```bash
python3 skills/skill-auditor/scripts/auditor.py optimize listing-generation --client codex --marketplace DE --scenario migration
python3 skills/skill-auditor/scripts/auditor.py optimize web-access --client antigravity --scenario browser --focus O2
python3 skills/skill-auditor/scripts/auditor.py optimize bookmarks-to-notion --client codex --scenario links-only --scale --matches 5 --changed-percent 10
```

未指定客户端默认检查共享入口。客户端层按相对路径覆盖共享文件。明确选择站点后排除另一站点的专属文档。入口中仍可能并列多种场景。O6 只作共享接口总览，不能与单技能筛选或规模参数混用。详细参数与边界见[优化指南](references/optimize.md)。

**回归用例** “$skill-auditor 帮我看德国站只迁移标题的流程”应选择 DE 和 migration。“$skill-auditor 评估一万条书签的开销”使用规模模拟。“生成德国站标题”和“导入一万条书签”均不应启动审核。

## 按需优化（2.1）

明确点名后，要求“审计，省流档”仍走原流程。要求“优化使用体验”走 Optimize。“全面体检”共享一次阅读预算，分开报告缺陷和优化建议。三种用法均先只读。完整标准见[优化指南](references/optimize.md)。

```bash
python3 skills/skill-auditor/scripts/auditor.py optimize bookmarks-to-notion --focus O2 --budget standard
python3 skills/skill-auditor/scripts/auditor.py optimize web-access --focus O3 --max-tokens 4000 --json
python3 skills/skill-auditor/scripts/auditor.py optimize --library --budget deep
```

单技能默认汇总 O1 结构、O2 交互、O3 执行开销、O4 自动化和 O5 续接。O6 跨技能需显式选择，指定技能时只列与其有关的结果。全库模式只检查 O6。Windows 可用 `py -3`。新命令复用原档位，静态线索提供位置、估算和核对办法。候选优先次序仅用于安排阅读，收益等级在场景核验后确定。只读取本地源码，不执行目标技能。

用户明确要求按个人历史案例做回归时，可使用仓库外的 `~/.config/agent-secrets/skill-auditor/local-rules.md`。其中的私人题库和偏好不进入 Git、公共账本或测试日志。按固定客户端、模型、上下文和工具条件对比基线与候选版本，分别标明静态检查、模拟、真实工具实测和未覆盖范围。题库案例及详细流程见[优化指南](references/optimize.md)。

**覆盖限制** 文档匹配排除示例代码块，客户端覆盖层分开比较。Python 用 AST 定位重复读取和循环写入，JS 只做声明段相同检查。跨库比较至少 8 行的顶层函数或 JS 声明段及入口直接提及的技能，无法证明等价性。交互、并发、幂等性和实际费用均需按场景验证。

**触发回归** “$skill-auditor 帮我把书签同步流程变得更好用”应选 O2。“/skill-auditor 查技能库重复建设”应选 O6。“$skill-auditor 审计 web-access，省流档”只做 Audit。“优化广告”和“帮我同步书签”均不应选择本技能。

<a id="incremental"></a>
## 增量审计与预算（2.0）

从仓库根运行，其他目录传脚本绝对路径。脚本模块须在同一 scripts 目录。Python 3.10+ 标准库，Git 可选。以下命令只读，支持 `--json`。

```bash
python3 skills/skill-auditor/scripts/auditor.py diff skill-auditor
python3 skills/skill-auditor/scripts/auditor.py plan web-access --budget standard --focus rules
python3 skills/skill-auditor/scripts/auditor.py slice skill-auditor --symbol build_skill_map --with-callers --with-tests --max-tokens 2500
python3 skills/skill-auditor/scripts/auditor.py slice skill-auditor --file references/audit-rubric.md --lines 7-19
```

- **diff** 比对生产脚本，递归发现 Python、JS 和 MJS，跳过测试、第三方、构建和样例目录。按函数、类、模块语句列出当前范围和估算量。已删除或排除的旧文件单列。旧版审查行号保持原样。先验证原范围，再找唯一内容匹配，必要时用本地 Git 查找引入该哈希的版本并校验原片段。没有可信基准时保守复审。只在唯一匹配和内容一致时复用，移位后仍检查上下文。新记录保留原哈希，并保存已完整覆盖的顶层符号、内容指纹及可核实的提交号。未提交的文件不会冒用 HEAD。
- **plan** 先列未结待办并检查适用条件，再按风险、改动、规则覆盖层和测试提及排序。待办的预算仅含摘要。可用 `--focus scripts` 或 `--focus rules` 限定。quick、standard、deep 分别最多 1、2、3 个候选，默认估算上限 2500、6000、12000。显式 `--max-tokens` 覆盖该值。计划依据源码粗估，实际阅读用 slice 分配剩余额度。
- **slice** 支持技能相对路径与闭区间行号。重名时加文件名或行号。完整函数附可验证的历史差异、同文件关联签名，可选调用点和测试引用。仅对正文（含行号、差异及引用）按内置估算器限额，标题、JSON、命令参数及模型计费另计。超限检查 omitted 并续读。JS 用声明和注释启发式识别，动态调用、别名、同名函数及跨文件依赖需人工复核。未直接提及不能证明缺少测试。
- **记账** 仅在授权且完整核验后使用 slice 或规则对计划 JSON 中的 recordArgs，作为脚本参数数组传递，追加 `--status clean` 或 `--status fixed`。修后先重新提取，哈希不符会拒绝。脚本块需有效的单文件行号，规则对必须完整追踪两个文件。原始 ledger show、map、overview 按存档范围显示 fresh/stale，细分状态查 diff。新脚本记录按需升级 schemaVersion，旧条目免迁移，脚本不会自动批准复审。
- **手动触发回归** 应选中“$skill-auditor 检查 web-access 最近的修改，省流档”。普通“看看最近的修改”和“同步技能到 GitHub”均不应隐式选中。另一端用 /skill-auditor 点名复测。

## 安装说明

普通使用者执行 `python3 setup.py` 默认**不会**安装本 Skill。仓库维护者按以下任一方式挂载：

```bash
# 维护者全量模式（挂载全部 Skill 含 sync-skills、skill-auditor 及维护者规则）
python3 <repo>/setup.py --maintainer

# 或仅单独挂载 skill-auditor（不改动维护者同步规则）
python3 <repo>/setup.py --only skill-auditor
```

---

## 命令行工具（`scripts/auditor.py`）

纯 Python 3 标准库，兼容 macOS / Windows / Linux（支持 `--json` 结构化输出；Windows 可用 `py -3` 或 `python`；在非仓库工作区运行时，将下方路径替换为 `<skill-dir>/scripts/auditor.py` 即可自动定位真实仓库）：

```bash
# 1. 全库总览（各 Skill 脚本行数、规则估算 Token、L1 告警数、账本 fresh/stale/deferred）
python3 skills/skill-auditor/scripts/auditor.py overview

# 2. 单 Skill 摸底地图（脚本列表、推荐规则冲突对、L1 死链/孤儿/参数漂移、账本状态）
python3 skills/skill-auditor/scripts/auditor.py map amazon-ads-optimizer

# 3. 万行大脚本 AST 切片 + 高危热点雷达（吞异常 / 超长函数 / 深嵌套 / 测试中未直接提及的函数）
python3 skills/skill-auditor/scripts/auditor.py outline amazon-ads-optimizer scripts/prepare_amazon_analysis.py --chunk-lines 500

# 4. 多规则文档地图（标题树、估算 Token、孤儿规则、死链、推荐两两查冲突 Pair）
python3 skills/skill-auditor/scripts/auditor.py rules-map listing-generation

# 5. 查看 / 记录 / 关闭哈希巡检账本
python3 skills/skill-auditor/scripts/auditor.py ledger show
python3 skills/skill-auditor/scripts/auditor.py ledger record \
  --skill web-access --kind rule-pair --target "SKILL.md<->references/cdp-api.md" \
  --status clean --files "skills/web-access/SKILL.md,skills/web-access/references/cdp-api.md" \
  --note "Verified commands and timeout flags match"
python3 skills/skill-auditor/scripts/auditor.py ledger resolve --skill web-access --id D-1
```

---

## 隐私与安全边界

- 本 Skill **不读取也不需要任何本地私有密钥文件**。
- `ledger.json` 位于公共仓库中，只允许记录纯技术巡检摘要；`auditor.py ledger record` 内置隐私守卫，写入个人路径、密钥前缀或非占位邮箱时直接报错拦截。
