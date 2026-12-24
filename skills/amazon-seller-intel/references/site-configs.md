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

Never dump raw `document.body.innerText.slice(0, 6000)` full of navbars, category dropdowns, and footers. Use these read-only extractors. Null indicates missing evidence. Confirm the page language, seller identity and count period before inferring scale. Treat unsupported layouts and missing fields as unverified.

**Amazon Seller Profile Page (`/sp?seller=...`):**
```js
() => {
  const txt = document.body?.innerText || '';
  const pick = re => txt.match(re)?.[0]?.trim() || null;
  const params = new URL(location.href).searchParams;
  const sellers = new Set(['seller','me','smid','merchant'].flatMap(k => params.getAll(k)));
  const links = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    try {
      const u = new URL(a.href, location.href);
      const me = u.searchParams.getAll('me');
      if (u.origin === location.origin && /^https?:$/.test(u.protocol) &&
          /^\/s\/?$/.test(u.pathname) && !u.username && !u.password &&
          sellers.size === 1 && me.length === 1 && /^A[A-Z0-9]{10,16}$/.test(me[0]) &&
          sellers.has(me[0])) links.add(u.href);
    } catch {}
  }
  const selector = '#feedback-content .a-row, [id*="feedback"] .a-section, [data-feedback-id]';
  const cards = Array.from(document.querySelectorAll(selector)).filter(e =>
    /out of 5 stars|von 5 Sternen|sur 5 étoiles|su 5 stelle|de 5 estrellas|星のうち/i.test(e.innerText));
  const seen = new Set(), latestFeedbacks = [], feedbackDates = [];
  for (const e of cards) {
    if (cards.some(child => child !== e && e.contains(child))) continue;
    const text = e.innerText.replace(/\s+/g, ' ').trim();
    const key = e.getAttribute('data-feedback-id') || text;
    if (seen.has(key)) continue;
    seen.add(key);
    latestFeedbacks.push(text);
    feedbackDates.push(e.querySelector('time')?.dateTime ||
      text.match(/\b(?:\d{1,4}[.\/-]\d{1,2}[.\/-]\d{1,4}|\d{1,2}\.?\s+\p{L}+\s+\d{4}|\p{L}+\s+\d{1,2},?\s+\d{4})\b/u)?.[0] || null);
    if (latestFeedbacks.length >= 5) break;
  }
  return {language:document.documentElement?.lang || null,
    deliverTo: document.querySelector('#glow-ingress-line2')?.innerText?.trim() || null,
    storefront: document.querySelector('#seller-name, h1')?.innerText?.trim() || null,
    ratingSummary: pick(/[\d.,]+\s*(?:out of 5 stars|von 5 Sternen|sur 5 étoiles|su 5 stelle|de 5 estrellas)[\s\S]{0,120}/i),
    feedbackPeriod: pick(/(?:past 12 months|letzten 12 Monaten|12 derniers mois|ultimi 12 mesi|últimos 12 meses)[\s\S]{0,80}/i),
    businessBlock: document.querySelector('#page-section-detail-seller-info, #seller-business-information')?.innerText?.slice(0,450) ||
      pick(/(?:Detailed Seller Information|Detaillierte Verkäuferinformationen|Geschäftsname|Unternehmensname|Informations détaillées sur le vendeur|Informazioni dettagliate sul venditore|Información detallada sobre el vendedor|特定商取引法に基づく表記)[\s\S]{0,450}/i),
    storefrontLink: links.size === 1 ? [...links][0] : null,
    latestFeedbacks, feedbackDates, feedbackSampleCount:latestFeedbacks.length };
}
```

**Amazon Storefront Products Page (`/s?me=...`) — includes monthly-sales badge:**
```js
() => {
  const rows = Array.from(document.querySelectorAll('[data-component-type="s-search-result"]'));
  const seen = new Set(), results = [];
  for (const el of rows) {
    const asin = el.getAttribute('data-asin')?.toUpperCase();
    if (!asin || !/^[A-Z0-9]{10}$/.test(asin) || seen.has(asin)) continue;
    seen.add(asin);
    if (results.length >= 24) continue;
    const txt = el.innerText || '';
    const badge = txt.match(/[\d][\d., \u00a0\u202f]*K?\+?\s*(?:bought in past month|Mal im letzten Monat gekauft|achet[ée]s? au cours du mois dernier|过去一个月内有.*购买)/i)?.[0] || null;
    const num = badge?.match(/^([\d., \u00a0\u202f]+)(K?)/i);
    const raw = num?.[1].trim() || '';
    const count = num?.[2] && /^\d+(?:[.,]\d+)?$/.test(raw) ? Number(raw.replace(',','.')) * 1000 :
      /^(?:\d+|\d{1,3}(?:[ \u00a0\u202f]\d{3})+)$/.test(raw) ? Number(raw.replace(/\s/g,'')) :
      /bought/i.test(badge) && /^\d{1,3}(?:,\d{3})+$/.test(raw) ? Number(raw.replace(/,/g,'')) :
      /gekauft/i.test(badge) && /^\d{1,3}(?:\.\d{3})+$/.test(raw) ? Number(raw.replace(/\./g,'')) : null;
    const get = q => el.querySelector(q)?.innerText?.trim() || null;
    results.push({asin, title:get('h2'), price:get('.a-price .a-offscreen'), rating:get('.a-icon-alt'),
      reviews:get('a[href*="customerReviews"] span'), boughtInPastMonth:badge,
      badgeCount:Number.isSafeInteger(count) ? count : null});
  }
  return {deliverTo: document.querySelector('#glow-ingress-line2')?.innerText?.trim() || null,
    countText:document.querySelector('[data-component-type="s-result-info-bar"]')?.innerText?.trim() || null,
    rawCount:rows.length, totalFound:null, sampleCount:results.length, uniqueValidAsinCount:seen.size,
    truncated:seen.size > results.length, results,
    isHumanCheck:/I am human|Check the box|Enter the characters you see/i.test(document.body?.innerText?.slice(0,1200) || '')};
}
```

**Amazon Product Detail Page (`/dp/<ASIN>`) — extract Brand & `Sold by` Seller ID (for Reverse Mode):**
```js
() => {
  const brand = document.querySelector('#bylineInfo')?.innerText?.trim() || null;
  for (const selector of ['#buybox #sellerProfileTriggerId, #desktop_buybox #sellerProfileTriggerId',
                          '#merchant-info a[href*="seller="]', '#sellerProfileTriggerId']) {
    const links = Array.from(document.querySelectorAll(selector)).filter(a => {
      try {
        const u = new URL(a.href, location.href);
        const ids = u.searchParams.getAll('seller');
        return u.origin === location.origin && ids.length === 1 && /^A[A-Z0-9]{10,16}$/.test(ids[0]) &&
          !a.closest('#aod-container, [hidden], [aria-hidden="true"]') && a.getClientRects().length;
      } catch { return false; }
    });
    if (!links.length) continue;
    if (new Set(links.map(a => new URL(a.href).searchParams.get('seller'))).size !== 1) break;
    return {brand,sellerName:links[0].innerText.trim(),sellerHref:links[0].href};
  }
  return {brand, sellerName:null, sellerHref:null};
}
```

**Qichacha Search Results Page (`qcc.com/web/search?key=...`) — never truncates #1 result:**
```js
() => { const txt = document.body ? document.body.innerText : ''; if (/扫码登录|短信\/密码登录/.test(txt) && !txt.includes('为您找到')) return { loginWall: true }; const idx = txt.indexOf('为您找到'); const firms = Array.from(document.querySelectorAll('a[href*="/firm/"]')).slice(0, 8).map(a => ({ name: a.innerText.trim(), href: a.href })); return { loginWall: false, summary: idx >= 0 ? txt.slice(idx, idx + 2200) : txt.slice(0, 1200), firms }; }
```

**Qichacha Firm Detail Page (`qcc.com/firm/...`) — core entity fields only:**
```js
() => {
  const txt = document.body?.innerText || '';
  const pick = re => txt.match(re)?.[0].trim() || null;
  const count = label => {
    const raw = pick(new RegExp(label + '\\s*[\\d,，. \\u00a0\\u202f]+万?'));
    const n = raw?.slice(label.length).trim() || '';
    const parsed = /^(?:\d+|\d{1,3}(?:[,，\s]\d{3})+)$/.test(n) ? Number(n.replace(/[,，\s]/g,'')) :
      /^\d+(\.\d+)?万$/.test(n) ? Number(n.slice(0,-1))*10000 : null;
    return {raw, value:Number.isSafeInteger(parsed) ? parsed : null};
  };
  return {title:document.title,header:pick(/统一社会信用代码[\s\S]{0,450}/),
    counts:{recruit:count('招聘'),trademark:count('商标信息'),patent:count('专利信息'),invest:count('对外投资')},
    info:pick(/工商信息[\s\S]{0,1400}/),shareholders:pick(/股东信息[\s\S]{0,600}/)};
}
```

## 3. Anti-Bot & Navigation Hygiene

- Always open `profile_url` first, then click the visible storefront link (`Visit the ... storefront` or localized equivalent like `Schaufenster besuchen` / `ストアフロントにアクセス`) instead of firing rapid direct reloads on `/s?me=...`.
- **Never `reload` directly on `/s?me=...` after changing zip code** (high chance of triggering `/checkpoint/continue`). If you switch zip code, return to `profile_url` and click the storefront link cleanly.
- If `Deliver to` already matches the target country (e.g., `New York 10001` on `amazon.com`), do **not** touch the location modal.
- If `isHumanCheck` is `true` or URL redirects to `/checkpoint/continue`, **stop immediately**—do not click checkboxes or solve challenges. Close the tab and report the already-captured scope cleanly.
- Always close any tab opened by this skill before replying.
