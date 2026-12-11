# Multi-Hop Entity, Brand & Recruitment Penetration Playbook

Use this recursive chain when an Amazon seller's storefront only exposes a Pinyin company name and address, or when starting from a limited company/brand clue.

## 0. High-Yield Source Priority Table (Minimize Wasted Searches & Tokens)

Always pick the highest-hit-rate source first instead of shotgunning generic searches:

| Target Data | First-Choice Source | What to Avoid (Saves Tokens & Rounds) |
| :--- | :--- | :--- |
| **Crack Rare-Character CN Name from Pinyin** | Browser `qcc.com` search by **exact room/building address** (1-shot hit) | Do NOT guess 10+ homophone combinations via `search_web`; avoid `aiqicha.baidu.com` (anti-devtools redirect to `about:blank`). |
| **Routine CN Corporate Summary** | `search_web` (`"<公司名>" site:qcc.com OR site:tianyancha.com`) | Save unlogged `qcc.com` browser quota (~5–6 pages before login wall) for exact-address lookups and core firm detail pages. |
| **US Trademarks & Brand Owners** | `search_web` (`site:trademarkia.com` / `site:justia.com` / `site:uspto.report`) | Do NOT open `trademarks.justia.com` directly in browser (almost always hits Cloudflare verification). |
| **SME Overseas Footprint & Brand Pivots** | `search_web` on `site:wildberries.ru` + `site:coupang.com` (often exposes credit code, English name, old address & brand tags) | Do NOT burn turns hammering `site:amazon.com/sp` alone (most US `/sp` pages are unindexed). |
| **Established / Large Seller Hidden Links** | `search_web` on `site:oag.ca.gov` (CA Prop 65) + `site:uspto.report` full-company trademarks | Skip for brand-new micro-sellers to save tokens. |
| **Recruitment / Team Size Check** | Check Qichacha `招聘` count **AND** run zero-cost `search_web` (`site:zhipin.com` with company name, brand, or industrial park/building); note that `招聘 = 0` does **not** rule out hiring via a sister payroll/social-insurance entity | Avoid *repeated* BOSS Zhipin browser loops on a single `招聘 = 0` shell company (triggers `about:blank` rate-limit); reserve browser BOSS checks for 1 targeted query or the discovered parent/operating entity. |

## 1. The 4-Hop Recursive Chain

```text
Amazon Profile (Pinyin Name + Exact Room Address)
  └─▶ Hop 1: Qichacha Exact-Address Search ──▶ True Chinese Name, Legal Rep, Capital, Founding Date, Credit Code
Amazon Storefront (Top 2–4 High-Review ASINs)
  └─▶ Hop 2: ASIN Brand Name ──▶ USPTO / Trademarkia / Justia ──▶ Trademark Owner Entity + Multi-Platform Presence
                                                                    └─▶ Repeat Hop 1 on Trademark Owner (Cross-Province Match)
Exact Room & Same-Building Address(es)
  └─▶ Hop 3: Qichacha Exact-Room & Building Search ──▶ One-Address-Multi-Shell Check + Same-Floor Weak Leads
All Identified Entities
  └─▶ Hop 4: Qichacha Recruitment Tab + site:zhipin.com / BOSS Zhipin ──▶ Real Team Size vs. Shell-Entity Verdict
```

## 2. Platform-Specific Tactics & Anti-Bot Boundaries

| Target Platform | Best Query Strategy | Known Guardrails (Never Bypass) |
| :--- | :--- | :--- |
| **企查查 (`qcc.com`)** | **Preferred** for exact-address lookup: `https://www.qcc.com/web/search?key=<URL编码门牌号>` (e.g., `XX工业区6号C栋512`). Works reliably even for rare-character company names where Pinyin guessing fails. Then open `/firm/<id>.html` for shareholder, capital, IP, and recruitment counts. | Unlogged view may truncate long lists or hide full phone numbers—never fabricate masked digits. Always close tabs after reading. |
| **爱企查 (`aiqicha.baidu.com`)** | Secondary fallback for address lookup if Qichacha misses. | May trigger frontend anti-devtools protection (`请关闭浏览器的调试窗口再访问页面` or redirect to `about:blank`). If triggered, switch immediately to Qichacha—do not attempt bypasses. |
| **USPTO / Justia / Trademarkia** | Prefer `search_web` first (`"<Brand>" USPTO OR Trademarkia OR Justia` and `"<SerialNumber>" "<Brand>"`) to extract Owner, Filing Date, and Class without hitting browser challenges. | Justia direct pages frequently serve Cloudflare verification (`challenges.cloudflare.com`). Never solve or bypass; rely on search summaries or official public records. |
| **BOSS 直聘 (`zhipin.com`)** | Start with `search_web` (`site:zhipin.com "<公司简称>"`). If user's browser is already signed in, run at most 1–2 clean searches (`https://www.zhipin.com/web/geek/jobs?query=<词>&city=<城市码>`). | Rapid consecutive navigations can trigger security redirects (`about:blank`). Stop immediately if redirected, close the tab, and report verified results only. |

## 3. Five-Signal Proof Standard for Cross-Province Dual-Entity Linkage

When Hop 2 reveals a trademark owner in a different city/province from the Amazon storefront entity (note: corporate databases often fail to auto-merge same-name legal reps across provinces), require converging signals before declaring a confirmed link:

1. **Exact Legal Rep Match**: Identical full name serving as legal rep / executive director in both entities.
2. **Matching Micro-Capital Structure**: Both entities share identical setup patterns (e.g., both 20,000 RMB sole-proprietor LLCs with zero public recruitment).
3. **Naming Echo**: Storefront name echoes Entity A's brand/root word while Entity B's rare-character Pinyin echoes the legal rep's name (or vice versa).
4. **Chronological Pipeline**: Entity A founded first → files US/EU trademark covering the exact niche → Entity B founded months later → launches Amazon storefront selling Entity A's trademarked SKUs.
5. **ASIN-to-Trademark Binding**: Multiple flagship ASINs in the storefront list Entity A's registered brand on Amazon and third-party cross-border aggregators (eBay, Walmart, SHEIN, MercadoLibre).

## 4. Neighbor / Same-Building Evidence Discipline

- **Exact Room Match (`一址多照`)**: Multiple unrelated-looking e-commerce entities registered to the exact same room number = strong cluster/agency-address signal.
- **Same Building / Same Floor**: Only flag neighbors as **弱线索 (Weak Lead)** when they share both **e-commerce/trade scope** AND **clustered founding dates (within days/weeks)** or **matching micro-capital**.
- **Mega Mixed-Use Complexes (1,000+ registered firms)**: Explicitly state that sharing a large commercial/residential complex proves zero affiliation.

## 5. Reverse Entity-to-Store Snowball Penetration (Track B: 由企查店 / 全渠道滚雪球深挖)

Trigger this track when the user starts with a Chinese/English company name, brand name, or credit code, or when Track A uncovers a multi-subsidiary group. **Never stop after a single empty Amazon search—feed every newly found clue into the next hop:**

1. **Corporate Tree, Historical Addresses & Name Variants**:
   - Query the company's legal rep, shareholders, wholly-owned subsidiaries (对外投资), **historical pre-change addresses (历史地址变更)**, official website, and shared landline/address clusters.
   - Generate **multiple English/Pinyin variants**: standard full Pinyin (e.g. `Shenzhenshi Example`), common short/phonetic English (`Shenzhen Examp Technology`), and bare root word. Older stores frequently still carry pre-change addresses or non-standard English spellings.
2. **Mandatory-Disclosure Platforms as Brand Pivots (High Hit Rate for SMEs)**:
   - Even when Amazon US `/sp` or AliExpress hides a small seller's license behind anti-bot/login walls, **Wildberries (`site:wildberries.ru`)**, **Coupang (`site:coupang.com`)**, **Ozon**, and **EU GPSR/compliance pages** often publicly index the exact English company name + Unified Social Credit Code + product listings.
   - Extract any **brand tags, product categories, and historical addresses** exposed on those platforms, then pivot those brand tags back onto **Amazon, AliExpress, Joom, DHgate, Lazada, eBay, Walmart, SHEIN, and Shopify**.
   - *White-Label Guardrail*: Check whether a pivoted brand tag is an exclusive trademark or a **shared white-label** used by multiple dropshippers/wholesalers; explicitly flag shared labels so the user does not over-attribute third-party listings.
3. **Full-Company US/EU Trademark Portfolio**:
   - Search `site:uspto.report "<Company English/Pinyin>"`, `site:trademarkia.com`, and `site:justia.com` (plus `"<LegalRep Pinyin>"` if SME) to pull all registered brands and trademark assignment chains across the parent and subsidiaries.
   - Tip: Exclude already-found brands (`-BRAND1 -BRAND2`) in follow-up queries to surface remaining long-tail brands.
4. **US Regulatory & Litigation Public Records (High-Value for Established Sellers)**:
   - **California Prop 65 Notices**: `site:oag.ca.gov "<Company Pinyin/English>"` or `site:oag.ca.gov "<Brand>"` — 60-Day Notices often list `Amazon.com, Inc.` alongside the exact Chinese entity, `d/b/a` storefront name, and product/ASIN.
   - **USPTO TTAB Oppositions**: Search `"<Company>" TTAB OR opposition site:plainsite.org` for disputed marks and related applicants.
5. **DTC / Shopify & Amazon `Sold by` Verification**:
   - For **DTC / Shopify**: Search the company's English name, **current + historical address fragments**, and discovered brand names paired with `shopify OR "privacy policy" OR "terms of service" OR "contact us"`.
   - For **Amazon**: Search `"<Brand>" Amazon "Sold by"` or inspect representative brand ASINs using the `/dp/<ASIN>` extractor in `references/site-configs.md` to capture live `seller=` ID; then verify each `/sp?seller=<ID>` (entity, address, 12m feedback, visible SKU count, `bought in past month` badges).
   - Optionally cross-check third-party public seller indexes (`sellersnooper`, `sellerratings`, `smartscout`, `importgenius`) as **secondary reference only**.
6. **Output Discipline & Honest Boundaries**:
   - Summarize clearly around the user's 4 core questions: **① 公司背景与架构 → ② 持有的品牌与全平台店铺（实锤 / 弱线索 / 未命中边界） → ③ 做什么的与运营特点 → ④ IP 风险与 1688 反查建议**.
   - For 3+ stores, categorize into 3 buckets (**已实锤活跃店铺 / 历史失效店铺 / 待核验品牌线索**) and provide both a clickable Markdown table and a copy-ready TSV code block for Excel / Feishu / SellerSprite.
   - If Amazon `/sp`, AliExpress license pages, or anonymous Shopify stores leave no public trace after exhausting all anchors (name variants + credit code + current/historical addresses + pivoted brands), explicitly state what was searched and why paid seller databases (e.g., SellerSprite / SmartScout / Keepa) or 1 user-supplied brand/ASIN clue would be needed to close the last gap.
