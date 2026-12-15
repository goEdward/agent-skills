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
