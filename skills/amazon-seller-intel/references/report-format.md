### Step 5: Deliver Structured Report

仅列与问题有关的项目。每项关系按[证据等级](entity-workflow.md)标注，附原始链接和时间。同源记录合并，保留反证。经营状态与归属分别判断。按需列出贸易双方、营销渠道、招聘及投诉样本，缺证时明确说明。

#### Single-Seller Mode
1. **One-line Conclusion**: When supported, state seller type (new micro-seller / niche boutique / mid-size multi-category / shell-isolated dual-entity seller / large distributor / IP-risk account) and overall IP risk verdict.
2. **Key Metrics Bar**: `🏪 Storefront | 📍 Entity & City | ⭐ Feedback (12m/Lifetime) | 📦 Visible SKUs | 📊 Est. Annual Orders`
3. **Penetration Graph (when multi-hop reveals 2+ entities or cross-platform brand)**: Include a concise `mermaid` `flowchart TD` linking Storefront → Store Entity → Brand/USPTO Trademark → Trademark Entity → Multi-Platform footprint.
4. **Company, Dual-Entity, Neighbor & Recruitment Findings**: Present verified corporate table(s), cross-verification proof if dual-entity, same-room/same-building neighbor verdict, and BOSS Zhipin recruitment status.
5. **Catalog, Playbook & IP Risk Table**: Group top visible ASINs by product line (max 4 columns: Product Line / Representative ASINs / Price & Reviews / Playbook & IP Assessment). Clearly distinguish strong IP vs. cultural trend vs. trademark/design-patent caveats.
6. **Supply Chain & 1688 Reverse-Sourcing**: Classify supply-chain depth (public mold / bundled public mold / light custom sampling / private mold) and list concrete **1688 reverse-search keywords** (and factory-belt sampling hints when 1688 has no exact stock match) per `references/seller-rubric.md`.
7. **Scope Note (only if partial)**: Note if `Deliver to` was non-local or if anti-bot challenges limited any step.

#### Multi-Seller / Matrix Mode (2+ Sellers or Track B)
Append:
1. **Side-by-Side Comparison Table**: Storefront (clickable link), Seller ID, Verified Entity/District, Visible SKUs, 12m Feedback, Est. Annual Orders, Top Monthly-Sales Badge (`bought in past month`), Core Brands/Categories, and IP Risk.
2. **Evidence Tiering (for Track B)**: Strictly separate `已实锤活跃店铺` (verified seller profile plus current offers), `历史/失效店铺`, and `待核验品牌线索`.
3. **Copy-Ready Export Block**: When 3+ stores are found (or user requests copyable format), include a clean TSV/Markdown code block (`Storefront\tSellerID\tBrand\tURL`) ready to paste into Excel, Feishu, or SellerSprite.
4. **Matrix-Account / Same-Company Likelihood**: Use registration and ownership records to verify links. Treat proximity, naming and timing as leads only.
