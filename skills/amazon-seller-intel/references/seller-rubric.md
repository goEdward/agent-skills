# Seller Profiling, IP Risk & 1688 Reverse-Sourcing Rubric

## 1. Seller Archetype Matrix

Combine deterministic order estimates (`scripts/seller_intel_helper.py estimate`) with catalog structure:

| Archetype | Typical Signals |
| :--- | :--- |
| **新店测款 / 小微卖家** | Lifetime/12m feedback `< 20`, visible SKUs `1–20`, mostly recent ASIN prefixes, 1–2 niche angles or cross-category test items. |
| **垂直精品 / 品牌卖家** | Focused single category, consistent brand packaging/naming, higher review counts per ASIN (100–5,000+), often registered trademark on USPTO/EUIPO. |
| **双主体 / 壳公司隔离型精铺** | 店铺主体为新设 1–2 万元自然人独资公司（0 商标、0 招聘、成立半年即出百余 SKU），但爆款 ASIN 挂牌的美标/欧标归属另一家跨省关联主体（常同法人/同命名规律），且品牌同步铺货至 eBay/Walmart/SHEIN 等多平台。 |
| **精铺 / 趋势中型卖家** | Visible SKUs `30–500`, 12m feedback `50–500`, strong seasonal/holiday rotation or TikTok/Etsy trend-chasing, heavy use of multi-pack/bundle pricing (`$20–$50`). |
| **泛铺 / 大卖矩阵号** | Visible SKUs `500+` (or multiple sister stores with similar naming/industrial park address), broad unrelated categories, automated pricing or bulk FBM/FBA catalog. |
| **高风险侵权 / 跟卖黑号** | Brand-name typos or famous IP keywords stuffed into titles, abnormally low prices undercutting brand owners, high 1-star counterfeit/item-not-as-described feedback, sudden burst of unrelated branded ASINs. |

## 2. IP & Infringement Risk Triage (4 Tiers)

1. **Tier 1 — 强版权知名 IP (High Risk)**: Disney, Marvel, Pokémon, Sanrio, NFL/NBA, anime/game characters, luxury logos. Unauthorized use in titles or visuals = clear infringement.
2. **Tier 2 — 组合商标词陷阱 (Medium Risk)**: Product concept is generic, but a brand registered a specific trademarked phrase (e.g., `GAGGLEVILLE PORCH GOOSE`, `VELCRO`, `ONESIE`, `FRISBEE`). Selling compatible goods is usually legal only if trademarked brand words are strictly excluded from titles/bullets/backend terms.
3. **Tier 3 — 流行文化通用梗 / 局部外观擦边 (Low-to-Medium Risk)**: Generic cultural trends (e.g., `Porch Goose`, `Highland Cow`, holiday tropes). Category itself is not an IP, but **specific movie-character outfits, original prints, stolen listing photos, or patented structures** can still trigger copyright/design-patent complaints. Always remind the user to check actual product photos and design patents before copying.
4. **Tier 4 — 纯通用标品 / 功能件 (Low Risk)**: Standard tools, generic mats, basic pet balls/mats without branded shapes or logos.

## 3. 1688 Reverse-Sourcing Rules (1688 反查词规则)

When users cannot find an Amazon seller's product on 1688, apply these 4 rules to translate English marketing titles into Chinese factory-floor search terms:

1. **剥离营销人群与场景词 (Strip Marketing Persona / Occasion)**:
   - Domestic factories rarely tag items by Western micro-niches like `Blind Dogs`, `Coworker Gift`, `Housewarming`, `Teacher Appreciation`, `Senior Dog`.
   - Remove the persona/occasion and keep only the physical object.
   - *Example*: `Blind Dogs Jingle Bell Balls` → `宠物内置铃铛球` / `狗发声响铃球`.
2. **拆解组合套装与附件 (Decompose Bundles & Kits)**:
   - Amazon sellers bundle cheap items (`5-Pack`, `36 Pcs`, `with 12 Outfits`, `with Grounding Plug`) to raise AOV (`$20–$45`) and block image search.
   - Split the bundle into the **core single unit + accessory** and advise cropping a single item (not the whole kit) for 1688 image search.
   - *Example*: `Anti Static ESD Mat Kit 17"X25" with Grounding Plug` → `防静电维修垫 45*60cm` + `美规接地插头`.
3. **英文卖点转工厂行话 & 单位换算 (Convert Units & Factory Jargon)**:
   - Convert inches to cm (`17"×25"` → `45×60cm`, `23"` → `58–60cm`, `7"` → `18cm`).
   - Map functional English terms to Chinese manufacturing terms:
     - `Unstuffed` → `无填充毛绒`
     - `Snuffle Mat` → `摇粒绒嗅闻垫`
     - `Poseable / Bendable` → `内置铝丝/铁丝可弯折`
     - `Rattan Woven` → `藤编 / 仿藤编`
     - `Magnetic Resin` → `磁吸树脂摆件`
4. **明确标注“现货搜词”还是“轻打样找厂” (Stock vs. Light-Sampling Verdict)**:
   - **纯公模 / 公模组套**：直接给出 2–3 个可直接复制到 1688 的精准中文词。
   - **海外小众爆款搬运（如 Etsy / TikTok 热点）**：明确提示“1688 大概率无现成现货，但无需昂贵注塑开模”，指出对应产业带找厂打样方向（如扬州/青岛毛绒宠物玩具厂、义乌节日布艺/派对工厂、泉州/潮州树脂摆件厂、深圳/东莞硅胶电子工具厂）。

## 4. Multi-Store Matrix-Account Checklist

When comparing 2+ sellers, evaluate 5 signals before calling them related:
1. **Business Address**: Same building/floor/industrial park vs. merely same district (e.g., Shenzhen Longgang hosts tens of thousands of unrelated sellers—same district alone is NOT proof).
2. **Business Name Pattern**: Same Pinyin naming style, shared root words, or consecutive registration patterns.
3. **Catalog Overlap**: Identical rare SKUs, identical bundle counts, or shared listing photo/copy style (vs. merely chasing the same viral trend like `Porch Goose`).
4. **Listing Timeline**: Synchronized ASIN launch windows or overlapping feedback timelines.
5. **Verdict Wording**: Label as `高度疑似关联` / `存在弱线索` / `暂无证据表明关联`—never assert affiliation without concrete overlap.
