# skill-auditor

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **来源仓库**：[https://github.com/goEdward/agent-skills](https://github.com/goEdward/agent-skills)（`skills/skill-auditor`）  
> **适用对象**：仅限仓库维护者（Maintainer-only），默认不包含在普通使用者安装中，且仅支持**手动显式触发**（`/skill-auditor` / `$skill-auditor`）。

面向跨平台多 Skill 仓库的**省额度、防发散、切片式**质量巡检与增量修复工具：

- **0 Token 确定性摸底**：先通过纯 Python 标准库脚本 `scripts/auditor.py` 生成全库总览（含**跨 Skill 触发词撞车预警**）、单 Skill 地图、大脚本 AST 分块目录 + 热点雷达、规则文档标题树 + **强/弱指令明确度（`dir=` / `[vague?]`）** + 孤儿/死链/冲突对建议，再由用户按剩余额度选择本次只审哪一小块。
- **严格两阶段 + 刻意不改动原则**：默认只读，仅输出带 `文件:行号` 证据的 `P0`/`P1` 编号表（禁止 P2 审美凑数，支持「刻意不改动 No-Op」裁决与低新颖度废话剔除）；仅修复用户点名的编号，且保持 macOS / Windows × Antigravity / Codex 四端一致。
- **跨设备哈希存档**：通过仓库内纯技术账本 `ledger.json` 记录已审切片的 SHA-256 内容哈希——代码/文档未改动时显示 `fresh`（跳过不重复花额度），一旦改动自动标 `stale`（提醒复审），并追踪延后待办项。

---

## 安装说明

普通使用者执行 `python3 setup.py` 默认**不会**安装本 Skill。仓库维护者按以下任一方式挂载：

```bash
# 维护者全量模式（挂载全部 Skill 含 sync-skills、skill-auditor 及维护者规则）
python3 <repo>/setup.py --maintainer

# 或仅单独挂载 skill-auditor（不改动维护者同步规则）
python3 <repo>/setup.py --only skill-auditor
```

---

## 0 Token 命令行工具（`scripts/auditor.py`）

纯 Python 3 标准库，兼容 macOS / Windows / Linux（支持 `--json` 结构化输出；Windows 可用 `py -3` 或 `python`；在非仓库工作区运行时，将下方路径替换为 `<skill-dir>/scripts/auditor.py` 即可自动定位真实仓库）：

```bash
# 1. 全库总览（各 Skill 脚本行数、规则估算 Token、L1 告警数、账本 fresh/stale/deferred）
python3 skills/skill-auditor/scripts/auditor.py overview

# 2. 单 Skill 摸底地图（脚本列表、推荐规则冲突对、L1 死链/孤儿/参数漂移、账本状态）
python3 skills/skill-auditor/scripts/auditor.py map amazon-ads-optimizer

# 3. 万行大脚本 AST 切片 + 高危热点雷达（吞异常 / 超长函数 / 深嵌套 / 未入测试函数）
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
