---
name: fba-clearance-eval
description: 评估亚马逊 FBA 标准尺寸滞销库存，比较继续清库存、移除、清算或弃置的成本，计算仓储费及长期仓储费（超龄库存附加费）。 Compare FBA clearance, removal, liquidation and disposal using landed costs and storage fees.
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/fba-clearance-eval"
---

# FBA Clearance vs. Removal Evaluator

运行 Python 脚本前先实测解释器版本。PATH 启动器不可用时，依次检查客户端随附的 Python、macOS Homebrew 和 `uv python find --offline --no-python-downloads`。用验证过的可执行文件绝对路径替代下文启动器，参数单独传递，脚本路径加引号。按实际任务检查所需模块。

更新本技能先读 [README](README.md#update)。

## Core Rule: Zero AI Mental Math (严禁 AI 直接算数字)

You MUST NOT calculate or estimate any numbers in your head or text response—including:
- Currency conversion (`RMB -> USD / EUR / GBP`)
- Volume conversion (`cm³ -> m³ -> ft³`, `in³ -> ft³`)
- Weight conversion (`lb <-> g`)
- Clearance months estimation (`qty / daily_sales / 30`)
- Base storage fees, aged inventory surcharge tiers, or 366+ day per-unit minimums
- Remaining 50% landed-cost benchmark, retention ratio, or batch totals

Instead, always extract the raw inputs from the user and run `scripts/fba_clearance_eval.py` (with `--json`), then report the exact numbers returned by the script.

## Supported Marketplaces & Defaults

- `US` (`USD`, billed per `ft³`, aged surcharge starts at day 181)
- `DE` (`EUR`, billed per `m³`, aged surcharge starts at day 241 — covers DE/EU standard rate card)
- `UK` (`GBP`, billed per `ft³`, aged surcharge starts at day 241)
- Default size tier: **Auto-detected when `LxWxH` dimensions are given** (`--size-tier auto`, default):
  - When `LxWxH` (e.g. `20x15x5` cm or `19x10x5in`) is passed, the script automatically classifies **Small Standard / Large Standard / Envelope / Small Parcel / Standard Parcel** (`standard` billing) vs. **Oversize** (`oversize` billing) using US (`18"×14"×8"` / 20 lb) and DE/UK (`45×34×26 cm` / 11.9 kg / 7.96 kg dim-weight) limits.
  - When only scalar volume (`0.142`) is given without dimensions, the calculator rules out standard size when the volume or weight exceeds its envelope. Otherwise verify the assumed size tier.
- Category supports `--category standard` (general), `--category apparel` (clothing/shoes/bags), and `--category hazmat` (dangerous goods). Both English and Chinese aliases are accepted directly by the script. See `references/fee-schedules-2026.md`.

## Batch checks

- Row values take priority over CLI defaults such as `--fx`, `--month` and `--months`. Report skipped cost rows. Confirm missing or conflicting measurement units before retrying.
- Use the quantities in each inventory age bucket. If the result is `NEEDS_AGE_CONFIRMATION`, show the batch storage range and ask for a more precise age breakdown before recommending a decision.
- A USD threshold stays in USD. For other currencies the script uses paired live rates when available or the paired reference rates. A manual settlement rate changes the cost conversion only.

## Workflow

### 1. Extract Required Inputs (Do Not Guess Missing Costs or Sizes)

Verify the user provided:
1. **Marketplace** (`US`, `DE`, or `UK`) — if unclear, ask before running.
2. **Landed cost per unit in RMB** (`cost_rmb`, procurement + first-leg shipping).
3. **Unit volume or package dimensions**:
   - Scalar volume (`0.001`) + unit (`m3` or `ft3`), OR
   - Dimensions (`20x15x5` in cm, or `10x8x2in` in inches).

Optional inputs (pass directly to script whenever mentioned, without pre-converting):
- `age_days`: current inventory age in days (if omitted, preserve the unknown age and ask; if user provides a range/tier like "270天+", clarify or pass the boundary and note it).
- `months`: expected months left to clear (or pass `qty` + `daily_sales` so the script computes months automatically).
- `weight_g` or `weight_lb`: enables exit fee estimates. Verify chargeable weight and liquidation eligibility.
- `expected_net_payout` (JSON/table alias `net_payout`, CLI `--net-payout`; never pass conflicting values): expected post-fee net cash payout per unit in marketplace currency (selling price minus referral fee, FBA fulfillment fee, and ad spend).
- `fx` / `--live-fx`: use `--live-fx` when user asks for current exchange rate or wants fresh conversion (falls back cleanly to built-in rates if offline).

If any of the 3 required inputs (`site`, `cost_rmb`, `volume/dimensions`) is missing, ask concisely before running.

### 2. Run the Deterministic Script

Locate `<skill-dir>` from this `SKILL.md` directory and run via `python3` on macOS/Linux (or `py -3` / `python` on Windows):

**Single SKU:**
```bash
python3 "<skill-dir>/scripts/fba_clearance_eval.py" \
  --site US --cost 35 --vol 0.001 --unit ft3 --age 280 --months 4 --weight-g 200 --live-fx --json
```

**Multiple SKUs (or pasted table/list):**
Pass a JSON array via `--batch-stdin` (no manual math):
```bash
python3 "<skill-dir>/scripts/fba_clearance_eval.py" --live-fx --json --batch-stdin <<'EOF'
[
  {"sku": "SKU-A", "site": "US", "cost_rmb": 35, "vol": "20x15x5", "age_days": 280, "qty": 120, "daily_sales": 1.5, "weight_g": 220},
  {"sku": "SKU-B", "site": "DE", "cost_rmb": 48, "vol": 0.001, "unit": "m3", "age_days": 370, "months": 2, "weight_g": 350}
]
EOF
```

**Spreadsheet / Seller Central Export (`.csv`, `.tsv`, `.txt`, `.xlsx`):**
When the user provides a Seller Central Monthly Storage Fees or FBA Inventory table (with an added RMB cost column), pass it directly via `--table-file` (zero manual transcription, zero external pip deps):
```bash
python3 "<skill-dir>/scripts/fba_clearance_eval.py" \
  --table-file "<path/to/report.xlsx>" --default-site US --live-fx --json --out-csv "<path/to/result.csv>"
```

If `--months` is not specified for a slow SKU, you may run `--months 1` and `--months 3` (or pass `qty` + `daily_sales`) so the user sees both the current month's fee and multi-month aging risk.

### 3. Present Results Clearly

Using only the exact numbers from the JSON output:
- 零日销且无期限时，`NEEDS_HORIZON` 仅预览首月成本，不建议继续或移除。另算 1、3 个月持有情景，明确无清完日期。用户已定期限则只按指定期限试算。分批卖出时注明整批费用按期初件数全程在库，不能当作逐月售出预测。
- 标明 2026 费表。美国站观察期跨入 2027 年 2 月及以后时，先核实适用的官方费表，未核实时只列旧费表情景，不作确定性结论。
- Only when issues is empty, lead with the **verdict** (`KEEP_CLEARING` / `BORDERLINE` / `STOP_OR_FLASH_CLEAR`) and the **50% landed-cost remaining value & retention %**.
- Show a compact breakdown: exchange rate used, converted total cost & 50% benchmark, monthly base storage + aged surcharge (explicitly highlight if `min_unit_triggered` is `true` at 366+ days), and cumulative cost over the clearance window.
- If `weight_g` was provided, show disposal vs. local removal vs. liquidation fee reference.
- Remind about key operational dates when relevant: aged inventory snapshots occur on the **15th of each month**, and Amazon US has announced consolidating aged/utilization fees into age-based storage rates starting **February 1, 2027**.

德站文本表格的 1.250 可能表示小数或千位。确认文件格式后，点小数用 `--number-format decimal-dot`，德式千位用 `--number-format de`。XLSX 数值单元格按原始数值读取。大件退回、弃置和清算分别计费，超重清算的取整按估算说明。

- 同一份德站表格混用德式金额与点小数重量时，确认重量格式后单独加 `--weight-number-format decimal-dot`。例如 `€2,50` 和 `1.250 kg` 可一起读取。多列重量若跨计费档位，先核对原始重量。
- 批量结果的 `skipped_zero_qty_rows` 列出跳过的零库存行（表格行号或从 1 开始的 JSON 序号）。负库存和库龄桶合计冲突需要核对。只提供体积时，重量超过标准件上限按大件计，其他商品仍需长宽高确认尺寸档。

### 费用证据与输入安全

- 用 --as-of YYYY-MM-DD 指明站点当地的库龄日期。已知最后在库日时一并传入 --exit-date YYYY-MM-DD，包含当天，不同时传 --months。仅提供 --year 和 --month 时，按月中快照库龄和整月持有计算。美国站 2027 年 2 月及以后、德英站 2027 年 4 月及以后只显示旧费率对照。存在 issues 时先报告原因和缺口，不给确定结论。未提供日期时核对默认本机日期与站点时差。
- 美国站用 --utilization-rate 提供已核实的每月每立方英尺附加费率。确认不适用时填 0，未知时只展示未含该项的基线。--billed-weight-g 填后台核实的退出计费重，另需实重。核查清算资格，未覆盖的特殊清算费率留空。库龄未知、期限不足、尺寸冲突时先补证。
- 多个可见工作表用 --sheet 选定。公式请重算后提供值表。总成本列用 --cost-basis batch 或 unit，混合格式用 --cost-number-format decimal-dot 或 de。核对平均在库量与当前件数，重复 SKU 需补店铺、仓库或批次。CSV 须指定新文件，公式前缀及前导零会加单引号，请以 JSON 核对原始标识并复核 excluded 和 known_subtotal。
