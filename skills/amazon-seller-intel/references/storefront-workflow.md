### Step 1: Parse Seller Input(s) Across Any Marketplace

Run `scripts/seller_intel_helper.py parse` (using `python3` on macOS/Linux, `py -3` or `python` on Windows) with all URLs or Seller IDs provided by the user:

```bash
python3 "<skill-dir>/scripts/seller_intel_helper.py" parse \
  "https://amazon.com/sp?seller=A1EXAMPLE00001" --json
```

- Supports any Amazon marketplace domain (`amazon.com`, `amazon.de`, `amazon.co.uk`, `amazon.co.jp`, `amazon.ca`, `amazon.fr`, `amazon.it`, `amazon.es`, `amazon.com.au`, etc.) and bare Seller IDs (defaulting to `--site US` if omitted).
- For a full comparison, if 2+ sellers are passed, enable **Comparison & Matrix-Link Mode** in Step 5.

### Step 2: Inspect Seller Profile & Storefront (Anti-Bot Safe)

Use public Amazon pages only in the built-in browser, without signing in or using a personal session. Follow `web-access` and [field reference](site-configs.md). For identity-only requests stop after verifying the business name in step 1 and close the task tab.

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
