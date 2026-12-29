# 企业反查与跨平台核验

先按[线索与证据表](entity-workflow.md)选分支。下列方法用于补证，按问题范围执行。使用 [页面字段参考](site-configs.md) 只取必要字段。站点拒绝访问、限流或验证码时停止该路径。

## 1. Platform-Specific Tactics & Anti-Bot Boundaries

| Target Platform | Best Query Strategy | Known Guardrails (Never Bypass) |
| :--- | :--- | :--- |
| **企查查 (`qcc.com`)** | **Preferred** for exact-address lookup: `https://www.qcc.com/web/search?key=<URL编码门牌号>` (e.g., `XX工业区6号C栋512`). Works reliably even for rare-character company names where Pinyin guessing fails. Then open `/firm/<id>.html` for shareholder, capital, IP, and recruitment counts. | Unlogged view may truncate long lists or hide full phone numbers—never fabricate masked digits. Always close tabs after reading. |
| **爱企查 (`aiqicha.baidu.com`)** | Secondary fallback for address lookup if Qichacha misses. | May trigger frontend anti-devtools protection (`请关闭浏览器的调试窗口再访问页面` or redirect to `about:blank`). If triggered, switch immediately to Qichacha—do not attempt bypasses. |
| **USPTO / Justia / Trademarkia** | Prefer public search first (`"<Brand>" USPTO OR Trademarkia OR Justia` and `"<SerialNumber>" "<Brand>"`) to extract Owner, Filing Date, and Class without hitting browser challenges. | Justia direct pages frequently serve Cloudflare verification (`challenges.cloudflare.com`). Never solve or bypass; rely on search summaries or official public records. |
| **BOSS 直聘 (`zhipin.com`)** | Start with public search (`site:zhipin.com "<公司简称>"`). If permitted by web-access, run at most 1–2 clean searches (`https://www.zhipin.com/web/geek/jobs?query=<词>&city=<城市码>`). | Rapid consecutive navigations can trigger security redirects (`about:blank`). Stop immediately if redirected, close the tab, and report verified results only. |

## 2. Five Signals for Cross-Province Dual-Entity Linkage

When brand research reveals a trademark owner in a different city/province from the Amazon storefront entity (note: corporate databases often fail to auto-merge same-name legal reps across provinces), treat these as leads only. Confirmation requires a direct record of the relationship:

1. **Exact Legal Rep Match**: Identical full name serving as legal rep / executive director in both entities.
2. **Matching Micro-Capital Structure**: Both entities share identical setup patterns (e.g., both 20,000 RMB sole-proprietor LLCs with zero public recruitment).
3. **Naming Echo**: Storefront name echoes Entity A's brand/root word while Entity B's rare-character Pinyin echoes the legal rep's name (or vice versa).
4. **Chronological Pipeline**: Entity A founded first → files US/EU trademark covering the exact niche → Entity B founded months later → launches Amazon storefront selling Entity A's trademarked SKUs.
5. **ASIN-to-Trademark Binding**: Multiple flagship ASINs in the storefront list Entity A's registered brand on Amazon and third-party cross-border aggregators (eBay, Walmart, SHEIN, MercadoLibre).

## 3. Neighbor / Same-Building Evidence Discipline

- **Exact Room Match (`一址多照`)**: Multiple unrelated-looking e-commerce entities registered to the exact same room number = strong cluster/agency-address signal.
- **Same Building / Same Floor**: Only flag neighbors as **弱线索 (Weak Lead)** when they share both **e-commerce/trade scope** AND **clustered founding dates (within days/weeks)** or **matching micro-capital**.
- **Mega Mixed-Use Complexes (1,000+ registered firms)**: Explicitly state that sharing a large commercial/residential complex proves zero affiliation.

## 4. Reverse Entity-to-Store Snowball Penetration (Track B: 由企查店 / 全渠道滚雪球深挖)

从已知公司、信用代码、品牌或已核实的关联公司开始。按需选择以下路径，检索失败时先换一个有依据的名称或来源。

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
6. 按[报告格式](report-format.md)区分店铺状态和关联证据等级，列明已核对的名称变体与仍缺的证据。
