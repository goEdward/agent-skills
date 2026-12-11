# Global Amazon Marketplace Configs & Extraction Snippets

## 1. Marketplace Reference Table

All entries below are mirrored in `scripts/seller_intel_helper.py`:

| Site | Domain | Marketplace ID | Currency | Default Local Zip | Feedback Rate Heuristic |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `US` | `www.amazon.com` | `ATVPDKIKX0DER` | USD | `10001` | 0.5% – 1.0% |
| `CA` | `www.amazon.ca` | `A2EUQ1WTGCTBG2` | CAD | `M5V 2T6` | 0.5% – 1.0% |
| `MX` | `www.amazon.com.mx` | `A1AM78C64UM0Y8` | MXN | `06600` | 0.5% – 1.2% |
| `UK` | `www.amazon.co.uk` | `A1F83G8C2ARO7P` | GBP | `SW1A 1AA` | 0.7% – 1.5% |
| `DE` | `www.amazon.de` | `A1PA6795UKMFR9` | EUR | `10115` | 0.8% – 1.8% |
| `FR` | `www.amazon.fr` | `A13V1IB3VIYZZH` | EUR | `75001` | 0.7% – 1.5% |
| `IT` | `www.amazon.it` | `APJ6JRA9NG5V4` | EUR | `20121` | 0.7% – 1.5% |
| `ES` | `www.amazon.es` | `A1RKKUPIHCS9HS` | EUR | `28001` | 0.7% – 1.5% |
| `NL` | `www.amazon.nl` | `A1805IZSGTT6HS` | EUR | `1012 JS` | 0.7% – 1.5% |
| `SE` | `www.amazon.se` | `A2NODRKZP88ZB9` | SEK | `111 22` | 0.6% – 1.2% |
| `PL` | `www.amazon.pl` | `A1C3SOZRARQ6R3` | PLN | `00-001` | 0.6% – 1.2% |
| `BE` | `www.amazon.com.be` | `AMEN7PMS3EDWL` | EUR | `1000` | 0.7% – 1.5% |
| `JP` | `www.amazon.co.jp` | `A1VC38T7YXB528` | JPY | `100-0001` | 0.8% – 1.8% |
| `AU` | `www.amazon.com.au` | `A39IBJ37TRP1C6` | AUD | `2000` | 0.6% – 1.2% |
| `SG` | `www.amazon.sg` | `A19VAU5U5O7RUS` | SGD | `018956` | 0.6% – 1.2% |
| `AE` | `www.amazon.ae` | `A2VIGQ35RCS4UG` | AED | `Dubai` | 0.5% – 1.2% |
| `SA` | `www.amazon.sa` | `A17E79C6D8DWNP` | SAR | `11564` | 0.5% – 1.2% |
| `IN` | `www.amazon.in` | `A21TJRUUN4KGV` | INR | `110001` | 0.5% – 1.2% |
| `BR` | `www.amazon.com.br` | `A2Q3Y263D00KWC` | BRL | `01310-100` | 0.5% – 1.2% |

## 2. Compact Field-Level DOM Extractors (Token-Lean)

Never dump raw `document.body.innerText.slice(0, 6000)` full of navbars, category dropdowns, and footers. Use these compact single-line extractors (~70% fewer tokens, zero truncation of first results):

**Amazon Seller Profile Page (`/sp?seller=...`):**
```js
() => { const txt = document.body ? document.body.innerText : ''; const pick = (re) => (txt.match(re) || [''])[0].trim(); const fb = Array.from(document.querySelectorAll('#feedback-content .a-row, [id*="feedback"] .a-section')).map(e => e.innerText.replace(/\s+/g, ' ').trim()).filter(s => /out of 5 stars.*By /i.test(s)).slice(0, 5); return { deliverTo: document.querySelector('#glow-ingress-line2')?.innerText?.trim() || '', storefront: document.querySelector('#seller-name, h1')?.innerText?.trim() || '', ratingSummary: pick(/[\d.]+\s*out of 5 stars[\s\S]{0,120}/i), businessBlock: pick(/Detailed Seller Information[\s\S]{0,450}/i), storefrontLink: document.querySelector('a[href*="me="]')?.href || '', latestFeedbacks: fb }; }
```

**Amazon Storefront Products Page (`/s?me=...`) — includes monthly-sales badge:**
```js
() => { const results = Array.from(document.querySelectorAll('[data-component-type="s-search-result"]')).slice(0, 24).map(el => { const txt = el.innerText || ''; const badge = (txt.match(/[\d,.]+K?\+?\s*(?:bought in past month|Mal im letzten Monat gekauft|achet[ée]s? au cours du mois dernier|过去一个月内有.*购买)/i) || [''])[0]; return { asin: el.getAttribute('data-asin'), title: el.querySelector('h2')?.innerText?.trim() || '', price: el.querySelector('.a-price .a-offscreen')?.innerText?.trim() || '', rating: el.querySelector('.a-icon-alt')?.innerText?.trim() || '', reviews: el.querySelector('a[href*="customerReviews"] span')?.innerText?.trim() || '', boughtInPastMonth: badge }; }); const countText = document.querySelector('[data-component-type="s-result-info-bar"]')?.innerText?.trim() || ''; const bodyHead = (document.body ? document.body.innerText : '').slice(0, 1200); return { deliverTo: document.querySelector('#glow-ingress-line2')?.innerText?.trim() || '', countText, totalFound: results.length, results, isHumanCheck: /I am human|Check the box|Enter the characters you see/i.test(bodyHead) }; }
```

**Amazon Product Detail Page (`/dp/<ASIN>`) — extract Brand & `Sold by` Seller ID (for Reverse Mode):**
```js
() => { const sellerLink = document.querySelector('#sellerProfileTriggerId, a[href*="/sp?seller="], a[href*="seller="]'); const brand = document.querySelector('#bylineInfo')?.innerText?.trim() || ''; return { brand, sellerName: sellerLink?.innerText?.trim() || '', sellerHref: sellerLink?.href || '' }; }
```

**Qichacha Search Results Page (`qcc.com/web/search?key=...`) — never truncates #1 result:**
```js
() => { const txt = document.body ? document.body.innerText : ''; if (/扫码登录|短信\/密码登录/.test(txt) && !txt.includes('为您找到')) return { loginWall: true }; const idx = txt.indexOf('为您找到'); const firms = Array.from(document.querySelectorAll('a[href*="/firm/"]')).slice(0, 8).map(a => ({ name: a.innerText.trim(), href: a.href })); return { loginWall: false, summary: idx >= 0 ? txt.slice(idx, idx + 2200) : txt.slice(0, 1200), firms }; }
```

**Qichacha Firm Detail Page (`qcc.com/firm/...`) — core entity fields only:**
```js
() => { const txt = document.body ? document.body.innerText : ''; const pick = (re) => (txt.match(re) || [''])[0].trim(); return { title: document.title, header: pick(/统一社会信用代码[\s\S]{0,450}/), counts: { recruit: pick(/招聘\s*\n?\s*\d+/), trademark: pick(/商标信息\s*\n?\s*\d+/), patent: pick(/专利信息\s*\n?\s*\d+/), invest: pick(/对外投资\s*\n?\s*\d+/) }, info: pick(/工商信息[\s\S]{0,1400}/), shareholders: pick(/股东信息[\s\S]{0,600}/) }; }
```

## 3. Anti-Bot & Navigation Hygiene

- Always open `profile_url` first, then click the visible storefront link (`Visit the ... storefront` or localized equivalent like `Schaufenster besuchen` / `ストアフロントにアクセス`) instead of firing rapid direct reloads on `/s?me=...`.
- **Never `reload` directly on `/s?me=...` after changing zip code** (high chance of triggering `/checkpoint/continue`). If you switch zip code, return to `profile_url` and click the storefront link cleanly.
- If `Deliver to` already matches the target country (e.g., `New York 10001` on `amazon.com`), do **not** touch the location modal.
- If `isHumanCheck` is `true` or URL redirects to `/checkpoint/continue`, **stop immediately**—do not click checkboxes or solve challenges. Close the tab and report the already-captured scope cleanly.
- Always close any tab opened by this skill before replying.
