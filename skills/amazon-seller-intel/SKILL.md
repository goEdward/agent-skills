---
name: amazon-seller-intel
description: Perform recursive snowball OSINT due diligence on cross-border e-commerce sellers and companies from any limited clue—Amazon seller URL/ID (all marketplaces), Chinese/English company name, brand name, ASIN, or credit code. Uncovers corporate background, historical addresses, linked entities, trademarks, multi-platform storefronts (Amazon, AliExpress, Wildberries, Coupang, Walmart, eBay, SHEIN, DTC), business model/traits, order volume, IP risk, and 1688 sourcing keywords. Trigger when the user shares a seller URL/ID or company/brand name to investigate, profile, compare, or uncover all its stores and business traits, or invokes /amazon-seller-intel or $amazon-seller-intel.
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/amazon-seller-intel"
---

# Amazon Seller Intel (跨境卖家与公司滚雪球背调)

## Mission & Core Rules

**Goal**: Given minimal user clues (a seller link, Seller ID, Chinese/English company name, brand, or ASIN), recursively cross-verify and feed every newly discovered anchor into the next hop until you build a complete profile of **who the company is, what brands & multi-platform stores it operates, what it sells, how it operates (traits/scale), its IP risks, and how to reverse-source its products on 1688**. Do **not** stop early just because the first search misses Amazon.

1. **No Raw Scraper Scripts Against Amazon**: Do not run `curl`, `requests`, or headless scrapers against Amazon pages. Delegate live browser access strictly through your `web-access` routing rules (preferring the active user browser adapter / CDP profile, never touching existing user tabs, and always closing newly opened tabs before finishing).
2. **Never Bypass Anti-Bot / CAPTCHA**: If any site shows `I am human`, CAPTCHA, Cloudflare challenge, login wall, or anti-devtools redirect (`about:blank`), stop that path immediately. Pivot to public search or alternative compliant sources, and clearly state the exact boundary reached.
3. **Iterative Snowball Discipline**: Every newly discovered clue—**non-standard English spellings** (phonetic/short variants alongside full Pinyin), **historical pre-change addresses**, **Unified Social Credit Code**, **legal rep**, **shared landline**, or **brand names exposed on Wildberries / Coupang / EU compliance pages**—must be fed back into follow-up searches to uncover hidden storefronts (Amazon, AliExpress, Joom, DHgate, eBay, Walmart, SHEIN, Shopify DTC).
4. **Deterministic Parsing & Volume Math**: Always use `scripts/seller_intel_helper.py` to normalize Amazon URLs/Seller IDs across marketplaces and compute estimated annual/monthly order ranges and seller tier—do not eyeball math.
5. **Always Include 1688 Reverse-Sourcing Guidance**: Unless the user explicitly opts out, every report MUST classify the supply-chain model (stock public mold / bundled public mold / light custom sampling / private mold) and provide de-marketed **1688 reverse-search keywords** following `references/seller-rubric.md`.
6. **Fact vs. Inference & Shared-Label Caution**: Clearly separate verified facts, inferences, and unverified public boundaries (e.g., anonymous Shopify DTC or unindexed Amazon `/sp` pages). When a brand tag discovered on AliExpress/Wildberries/DHgate is a **shared white-label**, warn explicitly that not all listings under that tag necessarily belong exclusively to the target company. Attach inline source links (`[站点·极短主题](url)`).
7. **Token & Search Efficiency Budget (Stop-Budget & High-Yield Routing)**:
   - Always follow the **High-Yield Source Priority Table** in `references/multi-hop-intel.md` and use the **compact field-level JS extractors** in `references/site-configs.md` (never dump raw 6,000-char page text full of navbars/footers).
   - **Default Tool Budgets**: Track A (Lightweight Single Store) targets **≤ 2 browser calls + ≤ 4 `search_web` calls**; Track B (Snowball Deep Dive) targets **≤ 5 browser calls + ≤ 8 `search_web` calls**. If the budget is reached, deliver verified findings first and ask whether to dig deeper.
   - **Qichacha Quota Conservation**: Run `search_web` first for routine corporate summaries; reserve unlogged Qichacha browser lookups for high-value tasks (exact-room lookup to crack rare-character Pinyin, key entity shareholder/recruitment check, and same-building neighbor scan).
   - **Smart Recruitment Check (Never Skip Blindly)**: Even when Qichacha shows `招聘 = 0`, cross-border sellers may still recruit under another linked entity (that handles payroll/social insurance) or have fresh listings unindexed by Qichacha. Always run a zero-cost `search_web` (`site:zhipin.com`) covering the company name, brand name, and office park/address first; only throttle *repeated* BOSS Zhipin browser navigations for `招聘 = 0` shell entities to avoid `about:blank` rate-limits. If any site hits a challenge/login wall/blank redirect, pivot immediately without retrying the same path.

## Workflow & Two-Tier Routing

Choose the right depth automatically so small-seller lookups stay fast and token-lean while group/company lookups uncover full matrices:

- **Track A — Store-to-Entity (Default Lightweight Mode)**: Triggered when the user gives 1+ Amazon seller URLs or Seller IDs. Follow Steps 1 → 5 below. If Hop 1/2 reveals a multi-subsidiary group, offer or escalate to Track B.
- **Track B — Entity-to-Store Matrix (Reverse / Group Mode)**: Triggered when the user directly gives a Chinese/English company name (e.g., asking for its linked companies and Amazon stores), or when escalating a large group. Follow `references/multi-hop-intel.md` Part 5 (corporate subsidiaries + `uspto.report` full-company trademarks + `oag.ca.gov` Prop 65 / TTAB compliance notices + brand-to-`Sold by` Seller ID discovery + multi-store health audit with copy-ready export).

### Step 1: Parse Seller Input(s) Across Any Marketplace

Run `scripts/seller_intel_helper.py parse` (using `python3` on macOS/Linux, `py -3` or `python` on Windows) with all URLs or Seller IDs provided by the user:

```bash
python3 "<skill-dir>/scripts/seller_intel_helper.py" parse \
  "https://amazon.com/sp?seller=A1EXAMPLE00001" --json
```

- Supports any Amazon marketplace domain (`amazon.com`, `amazon.de`, `amazon.co.uk`, `amazon.co.jp`, `amazon.ca`, `amazon.fr`, `amazon.it`, `amazon.es`, `amazon.com.au`, etc.) and bare Seller IDs (defaulting to `--site US` if omitted).
- If 2+ sellers are passed, enable **Comparison & Matrix-Link Mode** in Step 5.

### Step 2: Inspect Seller Profile & Storefront (Anti-Bot Safe)

Follow `references/site-configs.md` and `web-access` routing:

1. **Open Seller Profile (`profile_url`)** in a new tab and extract:
   - Storefront display name
   - Star rating, 12-month feedback count & positive %, lifetime feedback count (if shown), and dates of the latest 3–5 feedbacks (to gauge order velocity)
   - `Detailed Seller Information`: Business Name (often Pinyin for CN entities or GmbH/Ltd/LLC) and Business Address
   - Storefront products link (`Visit the ... storefront` / `a[href*="me=<SELLER_ID>"]`)
   - Current `Deliver to` location in the top bar
2. **Navigate to Storefront Products**:
   - **Prefer clicking the storefront link on the seller profile page** rather than jumping directly to `/s?me=...` after a zip-code reload (direct reloads on `/s?me=...` are more likely to trigger `/checkpoint/continue`).
   - Check `Deliver to`: if it is outside the target marketplace (e.g., showing Hong Kong on `amazon.com`), note that local-only FBA SKUs may be hidden. You may switch zip code once to the marketplace's `default_zip` from `parse`, but **stop immediately if `I am human` appears** and fall back to already captured data.
   - Extract total visible SKU count (`countText`, e.g., `1-16 of 268 results`) and the first page (16–30 items) of top-ranked ASINs: `asin`, `title`, `price`, `rating`, `reviews`, and **`boughtInPastMonth`** (Amazon's storefront monthly-sales badge, e.g. `100+ bought in past month`, to cross-check feedback-based order estimates).
3. **Close Tab Immediately**: Close the newly created tab as soon as extraction finishes (before writing the final reply).

### Step 3: Run Deterministic Volume & Tier Estimation

Feed the extracted numbers into `scripts/seller_intel_helper.py estimate`:

```bash
python3 "<skill-dir>/scripts/seller_intel_helper.py" estimate \
  --site US --feedback-12m 132 --sku-count 268 --min-price 16.99 --max-price 47.99 --json
```

Use the returned order-volume range, GMV range, and baseline tier together with catalog structure and ASIN prefix freshness (`references/seller-rubric.md`) to classify the seller.

### Step 4: Multi-Hop Entity, Brand, Neighborhood & Recruitment Penetration

Follow `references/multi-hop-intel.md` to recursively expand known signals (address, Pinyin name, top ASINs, brand names, legal rep) into a complete corporate picture—never stop at guessing Pinyin homophones:

1. **Hop 1 — Exact-Address Corporate Lookup (Crack Rare-Character Pinyin)**:
   - For CN entities listed in Pinyin, search the **exact street + building + room number** on Qichacha (`qcc.com`) first (preferred over Aiqicha which may trigger anti-devtools redirect to `about:blank`).
   - Extract exact Chinese legal name, legal representative, registered capital, founding date, Unified Social Credit Code, shareholder structure, IP count, and recruitment count.
2. **Hop 2 — Top-ASIN Brand → Trademark Owner Penetration (Uncover Shell/Parent Isolation)**:
   - Look up the actual **Brand name** attached to 2–4 top-reviewed ASINs (often different from the Amazon storefront name).
   - Search `"<Brand>" USPTO OR Trademarkia OR Justia` to retrieve trademark serial number, filing date, class/goods, and **Applicant/Owner entity** (and check multi-platform presence on eBay, Walmart, SHEIN, MercadoLibre).
   - If the trademark owner is a *different* corporate entity, run Hop 1 on that second entity and cross-check 5 linkage signals (shared legal rep, matching registered capital, naming echo between storefront/entity/rep, chronological sequence, and ASIN-to-trademark binding).
3. **Hop 3 — Same-Room & Same-Building Neighbor Check**:
   - Check whether the exact room number hosts only 1 company or multiple shell companies ("一址多照").
   - For small/medium industrial buildings (tens of companies), scan same-building/same-floor neighbors for same-week registrations, matching micro-capital patterns (`1–2万`), or shared e-commerce scope. For huge mixed-use complexes (thousands of companies), state explicitly that same-complex proximity alone proves nothing.
4. **Hop 4 — Recruitment Cross-Check (BOSS Zhipin / QCC)**:
   - Check Qichacha recruitment counts, `site:zhipin.com`, and (if the user's browser is logged in) targeted BOSS Zhipin search for the store entity, trademark entity, and strong-lead neighbors.
   - Respect anti-bot limits: query at most 1–2 entities per pass; if BOSS Zhipin or Cloudflare/Justia redirects to `about:blank` or a security challenge, **stop immediately without bypassing** and report verified scope.
5. **IP & Niche Origin Check**:
   - For trendy or unusual product lines, verify whether the concept is a protected IP, a generic cultural trend (e.g., Etsy/TikTok origin), or has composite trademark traps.

### Step 5: Deliver Structured Report

#### Single-Seller Mode
1. **One-line Conclusion**: Directly state seller type (new micro-seller / niche boutique / mid-size multi-category / shell-isolated dual-entity seller / large distributor / IP-risk account) and overall IP risk verdict.
2. **Key Metrics Bar**: `🏪 Storefront | 📍 Entity & City | ⭐ Feedback (12m/Lifetime) | 📦 Visible SKUs | 📊 Est. Annual Orders`
3. **Penetration Graph (when multi-hop reveals 2+ entities or cross-platform brand)**: Include a concise `mermaid` `flowchart TD` linking Storefront → Store Entity → Brand/USPTO Trademark → Trademark Entity → Multi-Platform footprint.
4. **Company, Dual-Entity, Neighbor & Recruitment Findings**: Present verified corporate table(s), cross-verification proof if dual-entity, same-room/same-building neighbor verdict, and BOSS Zhipin recruitment status.
5. **Catalog, Playbook & IP Risk Table**: Group top visible ASINs by product line (max 4 columns: Product Line / Representative ASINs / Price & Reviews / Playbook & IP Assessment). Clearly distinguish strong IP vs. cultural trend vs. trademark/design-patent caveats.
6. **Supply Chain & 1688 Reverse-Sourcing**: Classify supply-chain depth (public mold / bundled public mold / light custom sampling / private mold) and list concrete **1688 reverse-search keywords** (and factory-belt sampling hints when 1688 has no exact stock match) per `references/seller-rubric.md`.
7. **Scope Note (only if partial)**: Note if `Deliver to` was non-local or if anti-bot challenges limited any step.

#### Multi-Seller / Matrix Mode (2+ Sellers or Track B)
Append:
1. **Side-by-Side Comparison Table**: Storefront (clickable link), Seller ID, Verified Entity/District, Visible SKUs, 12m Feedback, Est. Annual Orders, Top Monthly-Sales Badge (`bought in past month`), Core Brands/Categories, and IP Risk.
2. **Evidence Tiering (for Track B)**: Strictly separate `已实锤活跃店铺` (verified on Amazon `/sp`), `历史/失效店铺`, and `待核验品牌线索`.
3. **Copy-Ready Export Block**: When 3+ stores are found (or user requests copyable format), include a clean TSV/Markdown code block (`Storefront\tSellerID\tBrand\tURL`) ready to paste into Excel, Feishu, or SellerSprite.
4. **Matrix-Account / Same-Company Likelihood**: Judge strictly by address proximity, naming echo, legal rep, trademark ownership, and listing timeline.
