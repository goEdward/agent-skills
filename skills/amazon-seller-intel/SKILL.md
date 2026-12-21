---
name: amazon-seller-intel
description: 查卖家、卖家背调、竞对调查、品牌溯源或供应链调查。根据店铺链接、卖家 ID、公司名、品牌、ASIN 或信用代码追查跨境卖家的关联公司、多平台店铺和经营情况。仅查询卖家群体的经验或论坛讨论时跳过。 Investigate Amazon sellers and related companies, brands, storefronts and sourcing clues.
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/amazon-seller-intel"
---

# Amazon Seller Intel (跨境卖家与公司滚雪球背调)

更新本技能先读 [README](README.md#update)。

## 先判断用户要查到哪一步

“只查主体”“这家店是哪家公司”“只核实注册名”等限定主体的请求到此分流。缺店铺、站点或身份线索先补齐。用下方解析脚本核实卖家标识和公开店铺主体，必要时以登记信息交叉验证。只返回店铺、法定主体、证据链接和不确定项，证据不足就说明缺口。遵守联网与访问限制，跳过销量、关联公司、招聘、品牌矩阵、1688 和完整报告。用户另要求关联店铺或供应链时再按相应范围展开。

## Mission & Core Rules (full investigation)

**Goal**: Given minimal user clues (a seller link, Seller ID, Chinese/English company name, brand, or ASIN), recursively cross-verify and feed every newly discovered anchor into the next hop until you build a complete profile of **who the company is, what brands & multi-platform stores it operates, what it sells, how it operates (traits/scale), its IP risks, and how to reverse-source its products on 1688**. Do **not** stop early just because the first search misses Amazon.

1. **No Raw Scraper Scripts Against Amazon**: Do not run `curl`, `requests`, or headless scrapers against Amazon pages. Delegate live browser access strictly through your `web-access` routing rules (preferring the active user browser adapter / CDP profile, never touching existing user tabs, and always closing newly opened tabs before finishing).
2. **Never Bypass Anti-Bot / CAPTCHA**: If any site shows `I am human`, CAPTCHA, Cloudflare challenge, login wall, or anti-devtools redirect (`about:blank`), stop that path immediately. Pivot to public search or alternative compliant sources, and clearly state the exact boundary reached.
3. **Iterative Snowball Discipline**: Every newly discovered clue—**non-standard English spellings** (phonetic/short variants alongside full Pinyin), **historical pre-change addresses**, **Unified Social Credit Code**, **legal rep**, **shared landline**, or **brand names exposed on Wildberries / Coupang / EU compliance pages**—must be fed back into follow-up searches to uncover hidden storefronts (Amazon, AliExpress, Joom, DHgate, eBay, Walmart, SHEIN, Shopify DTC).
4. **Deterministic Parsing & Volume Math**: Always use `scripts/seller_intel_helper.py` to normalize Amazon URLs/Seller IDs across marketplaces and estimate seller scale. Report annual and monthly ranges only for 12-month feedback. Label lifetime estimates as cumulative and leave unknown periods unestimated.
5. **Always Include 1688 Reverse-Sourcing Guidance**: Unless the user explicitly opts out, every report MUST classify the supply-chain model (stock public mold / bundled public mold / light custom sampling / private mold) and provide de-marketed **1688 reverse-search keywords** following `references/seller-rubric.md`.
6. **Fact vs. Inference & Shared-Label Caution**: Clearly separate verified facts, inferences, and unverified public boundaries (e.g., anonymous Shopify DTC or unindexed Amazon `/sp` pages). When a brand tag discovered on AliExpress/Wildberries/DHgate is a **shared white-label**, warn explicitly that not all listings under that tag necessarily belong exclusively to the target company. Attach inline source links (`[站点·极短主题](url)`).
7. **Token & Search Efficiency Budget (Stop-Budget & High-Yield Routing)**:
   - Always follow the **High-Yield Source Priority Table** in `references/multi-hop-intel.md` and use the **compact field-level JS extractors** in `references/site-configs.md` (never dump raw 6,000-char page text full of navbars/footers).
   - **Default Tool Budgets**: Track A (Lightweight Single Store) targets **≤ 2 browser calls + ≤ 4 native web search calls**; Track B (Snowball Deep Dive) targets **≤ 5 browser calls + ≤ 8 native web search calls**. If the budget is reached, deliver verified findings first and ask whether to dig deeper.
   - **Qichacha Quota Conservation**: Run native web search first for routine corporate summaries; reserve unlogged Qichacha browser lookups for high-value tasks (exact-room lookup to crack rare-character Pinyin, key entity shareholder/recruitment check, and same-building neighbor scan).
   - **Smart Recruitment Check (Never Skip Blindly)**: Even when Qichacha shows `招聘 = 0`, cross-border sellers may still recruit under another linked entity (that handles payroll/social insurance) or have fresh listings unindexed by Qichacha. Always run a zero-cost native web search (`site:zhipin.com`) covering the company name, brand name, and office park/address first; only throttle *repeated* BOSS Zhipin browser navigations for `招聘 = 0` shell entities to avoid `about:blank` rate-limits. If any site hits a challenge/login wall/blank redirect, pivot immediately without retrying the same path.

## Workflow & Two-Tier Routing

Choose the right depth automatically so small-seller lookups stay fast and token-lean while group/company lookups uncover full matrices:

- **Track A — Store-to-Entity (Default Lightweight Mode)**: Triggered when the user gives 1+ Amazon seller URLs or Seller IDs. Follow the linked execution checklist. If Hop 1/2 reveals a multi-subsidiary group, offer or escalate to Track B.
- **Track B — Entity-to-Store Matrix (Reverse / Group Mode)**: Triggered when the user directly gives a Chinese/English company name (e.g., asking for its linked companies and Amazon stores), or when escalating a large group. Follow `references/multi-hop-intel.md` Part 5 (corporate subsidiaries + `uspto.report` full-company trademarks + `oag.ca.gov` Prop 65 / TTAB compliance notices + brand-to-`Sold by` Seller ID discovery + multi-store health audit with copy-ready export).

If the target is missing, ask for a seller link, ID, brand or company before loading detailed steps or searching. General community discussions about sellers belong to web-access.

### Execution checklist

Resolve all script and reference paths from the mounted skill root. Read the relevant instructions before each stage.

1. For seller IDs, store links or ASINs, follow [Steps 1–3](references/storefront-workflow.md) to normalize inputs, verify the profile and catalog, and calculate order ranges. For company-first requests, defer this until a store is identified.
2. For entity verification follow [Step 4](references/entity-workflow.md). Expand the group matrix only for Track B. Keep unverified links distinct from confirmed stores.
3. For a full report load [Step 5](references/report-format.md) and use the single or matrix format. For a narrow follow-up reuse prior evidence and answer only the requested field. Keep source links and uncertainty explicit.
