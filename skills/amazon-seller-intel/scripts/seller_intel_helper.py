#!/usr/bin/env python3
"""Deterministic URL parser and order-volume estimator for amazon-seller-intel.

Cross-platform Python 3 standard-library CLI (macOS / Windows / Linux).
No network calls or scraping are performed by this script.
"""

from __future__ import annotations

import argparse
import math
import json
import re
import sys
from typing import Any
from urllib.parse import parse_qs, urlparse

# Global Amazon marketplace definitions
MARKETPLACES: dict[str, dict[str, Any]] = {
    "US": {
        "domain": "www.amazon.com",
        "marketplace_id": "ATVPDKIKX0DER",
        "currency": "USD",
        "default_zip": "10001",
        "feedback_rate_low": 0.005,
        "feedback_rate_high": 0.010,
    },
    "CA": {
        "domain": "www.amazon.ca",
        "marketplace_id": "A2EUQ1WTGCTBG2",
        "currency": "CAD",
        "default_zip": "M5V 2T6",
        "feedback_rate_low": 0.005,
        "feedback_rate_high": 0.010,
    },
    "MX": {
        "domain": "www.amazon.com.mx",
        "marketplace_id": "A1AM78C64UM0Y8",
        "currency": "MXN",
        "default_zip": "06600",
        "feedback_rate_low": 0.005,
        "feedback_rate_high": 0.012,
    },
    "UK": {
        "domain": "www.amazon.co.uk",
        "marketplace_id": "A1F83G8C2ARO7P",
        "currency": "GBP",
        "default_zip": "SW1A 1AA",
        "feedback_rate_low": 0.007,
        "feedback_rate_high": 0.015,
    },
    "DE": {
        "domain": "www.amazon.de",
        "marketplace_id": "A1PA6795UKMFR9",
        "currency": "EUR",
        "default_zip": "10115",
        "feedback_rate_low": 0.008,
        "feedback_rate_high": 0.018,
    },
    "FR": {
        "domain": "www.amazon.fr",
        "marketplace_id": "A13V1IB3VIYZZH",
        "currency": "EUR",
        "default_zip": "75001",
        "feedback_rate_low": 0.007,
        "feedback_rate_high": 0.015,
    },
    "IT": {
        "domain": "www.amazon.it",
        "marketplace_id": "APJ6JRA9NG5V4",
        "currency": "EUR",
        "default_zip": "20121",
        "feedback_rate_low": 0.007,
        "feedback_rate_high": 0.015,
    },
    "ES": {
        "domain": "www.amazon.es",
        "marketplace_id": "A1RKKUPIHCS9HS",
        "currency": "EUR",
        "default_zip": "28001",
        "feedback_rate_low": 0.007,
        "feedback_rate_high": 0.015,
    },
    "NL": {
        "domain": "www.amazon.nl",
        "marketplace_id": "A1805IZSGTT6HS",
        "currency": "EUR",
        "default_zip": "1012 JS",
        "feedback_rate_low": 0.007,
        "feedback_rate_high": 0.015,
    },
    "SE": {
        "domain": "www.amazon.se",
        "marketplace_id": "A2NODRKZP88ZB9",
        "currency": "SEK",
        "default_zip": "111 22",
        "feedback_rate_low": 0.006,
        "feedback_rate_high": 0.012,
    },
    "PL": {
        "domain": "www.amazon.pl",
        "marketplace_id": "A1C3SOZRARQ6R3",
        "currency": "PLN",
        "default_zip": "00-001",
        "feedback_rate_low": 0.006,
        "feedback_rate_high": 0.012,
    },
    "BE": {
        "domain": "www.amazon.com.be",
        "marketplace_id": "AMEN7PMS3EDWL",
        "currency": "EUR",
        "default_zip": "1000",
        "feedback_rate_low": 0.007,
        "feedback_rate_high": 0.015,
    },
    "JP": {
        "domain": "www.amazon.co.jp",
        "marketplace_id": "A1VC38T7YXB528",
        "currency": "JPY",
        "default_zip": "100-0001",
        "feedback_rate_low": 0.008,
        "feedback_rate_high": 0.018,
    },
    "AU": {
        "domain": "www.amazon.com.au",
        "marketplace_id": "A39IBJ37TRP1C6",
        "currency": "AUD",
        "default_zip": "2000",
        "feedback_rate_low": 0.006,
        "feedback_rate_high": 0.012,
    },
    "SG": {
        "domain": "www.amazon.sg",
        "marketplace_id": "A19VAU5U5O7RUS",
        "currency": "SGD",
        "default_zip": "018956",
        "feedback_rate_low": 0.006,
        "feedback_rate_high": 0.012,
    },
    "AE": {
        "domain": "www.amazon.ae",
        "marketplace_id": "A2VIGQ35RCS4UG",
        "currency": "AED",
        "default_zip": "Dubai",
        "feedback_rate_low": 0.005,
        "feedback_rate_high": 0.012,
    },
    "SA": {
        "domain": "www.amazon.sa",
        "marketplace_id": "A17E79C6D8DWNP",
        "currency": "SAR",
        "default_zip": "11564",
        "feedback_rate_low": 0.005,
        "feedback_rate_high": 0.012,
    },
    "IN": {
        "domain": "www.amazon.in",
        "marketplace_id": "A21TJRUUN4KGV",
        "currency": "INR",
        "default_zip": "110001",
        "feedback_rate_low": 0.005,
        "feedback_rate_high": 0.012,
    },
    "BR": {
        "domain": "www.amazon.com.br",
        "marketplace_id": "A2Q3Y263D00KWC",
        "currency": "BRL",
        "default_zip": "01310-100",
        "feedback_rate_low": 0.005,
        "feedback_rate_high": 0.012,
    },
}

DOMAIN_TO_SITE: dict[str, str] = {}
for _site, _cfg in MARKETPLACES.items():
    _dom = _cfg["domain"].lower()
    DOMAIN_TO_SITE[_dom] = _site
    if _dom.startswith("www."):
        DOMAIN_TO_SITE[_dom[4:]] = _site

MARKETPLACE_ID_TO_SITE: dict[str, str] = {
    _cfg["marketplace_id"]: _site for _site, _cfg in MARKETPLACES.items()
}

SELLER_ID_RE = re.compile(r"^A[A-Z0-9]{10,16}$")


def normalize_site(site: str) -> str:
    code = site.strip().upper()
    if code == "GB":
        code = "UK"
    if code not in MARKETPLACES:
        raise ValueError(f"Unsupported marketplace site: {site}")
    return code


def parse_seller_target(raw: str, default_site: str = "US") -> dict[str, Any]:
    text = raw.strip()
    if not text:
        raise ValueError("Empty seller input")

    site = normalize_site(default_site)
    seller_id = ""
    site_basis = "default"

    # Case 1: bare Seller ID
    if SELLER_ID_RE.match(text.upper()):
        seller_id = text.upper()
    else:
        url_candidate = text if "://" in text else f"https://{text}"
        parsed = urlparse(url_candidate)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"}:
            raise ValueError("Expected an HTTP(S) Amazon URL")
        site = next((code for domain, code in DOMAIN_TO_SITE.items()
                     if host == domain or host.endswith("." + domain)), None)
        if site is None:
            raise ValueError(f"Unrecognized Amazon domain: {host}")

        qs = parse_qs(parsed.query, keep_blank_values=True)
        mp_values = {value.strip().upper() for key, values in qs.items()
                     if key.casefold() == "marketplaceid" for value in values}
        if mp_values and mp_values != {MARKETPLACES[site]["marketplace_id"]}:
            raise ValueError("Unknown or conflicting marketplace ID for Amazon domain")
        site_basis = "domain_and_id" if mp_values else "domain"

        ids = {value.strip().upper() for key, values in qs.items()
               if key.lower() in {"seller", "me", "merchant", "smid"}
               for value in values if value.strip()}
        if len(ids) > 1:
            raise ValueError("Multiple conflicting Seller IDs")
        seller_id = next(iter(ids), "")

    if not SELLER_ID_RE.match(seller_id):
        raise ValueError(f"Could not extract a valid Amazon Seller ID from: {raw}")

    cfg = MARKETPLACES[site]
    domain = cfg["domain"]
    mp_id = cfg["marketplace_id"]
    return {
        "input": raw,
        "site_basis": site_basis,
        "seller_id": seller_id,
        "site": site,
        "domain": domain,
        "marketplace_id": mp_id,
        "currency": cfg["currency"],
        "default_zip": cfg["default_zip"],
        "profile_url": f"https://{domain}/sp?seller={seller_id}",
        "storefront_url": f"https://{domain}/s?me={seller_id}&marketplaceID={mp_id}",
    }


def estimate_seller_scale(
    site: str,
    feedback_12m: int | None = None,
    feedback_lifetime: int | None = None,
    sku_count: int | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
) -> dict[str, Any]:
    site_code = normalize_site(site)
    cfg = MARKETPLACES[site_code]

    basis = "12m"
    fb = feedback_12m
    if fb is None:
        if feedback_lifetime is not None:
            fb = feedback_lifetime
            basis = "lifetime_fallback"
        else:
            fb = 0
            basis = "none"

    for value in (feedback_12m, feedback_lifetime, sku_count):
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("Expected a non-negative integer count")
    if feedback_12m is not None and feedback_lifetime is not None and feedback_12m > feedback_lifetime:
        raise ValueError("12-month feedback exceeds lifetime feedback")
    for price in (min_price, max_price):
        if price is not None and (type(price) not in (float, int) or not math.isfinite(price)
                                  or round(price, 2) <= 0):
            raise ValueError("Price must be positive and finite")
    if min_price is not None and max_price is not None and min_price > max_price:
        raise ValueError("Minimum price exceeds maximum")

    rate_low = cfg["feedback_rate_low"]
    rate_high = cfg["feedback_rate_high"]

    # Higher feedback rate -> conservative (lower) order estimate
    est_orders_low = round(fb / rate_high) if fb > 0 else 0
    est_orders_high = round(fb / rate_low) if fb > 0 else 0
    est_monthly_low = round(est_orders_low / 12) if fb > 0 else 0
    est_monthly_high = round(est_orders_high / 12) if fb > 0 else 0

    avg_price: float | None = None
    if min_price is not None and max_price is not None:
        avg_price = round((min_price + max_price) / 2.0, 2)
    elif min_price is not None:
        avg_price = round(min_price, 2)
    elif max_price is not None:
        avg_price = round(max_price, 2)

    est_gmv_low: float | None = None
    est_gmv_high: float | None = None
    if avg_price is not None and fb > 0:
        est_gmv_low = round(est_orders_low * avg_price, 2)
        est_gmv_high = round(est_orders_high * avg_price, 2)

        if not math.isfinite(est_gmv_high):
            raise ValueError("GMV estimate out of range")

    # Historical feedback is evidence for lifetime orders only.
    current = feedback_12m or 0
    skus = sku_count or 0
    if not current and sku_count is None:
        tier = "未知（缺少反馈与 SKU 规模证据）"
    elif current <= 15 and skus <= 20:
        tier = "新店测款 / 小微卖家"
    elif current >= 500 or skus >= 500:
        tier = "大卖 / 泛铺大号"
    elif current >= 50 or skus >= 50:
        tier = "成熟中型精铺 / 精品卖家"
    else:
        tier = "成长期中小卖家"

    return {
        "site": site_code,
        "currency": cfg["currency"],
        "feedback_basis": basis,
        "feedback_used": fb,
        "feedback_rate_range": [rate_low, rate_high],
        "sku_count": sku_count,
        "est_annual_orders": [est_orders_low, est_orders_high] if basis == "12m" and fb else None,
        "est_lifetime_orders": [est_orders_low, est_orders_high] if basis == "lifetime_fallback" and fb else None,
        "est_lifetime_gmv": [est_gmv_low, est_gmv_high] if basis == "lifetime_fallback" and est_gmv_low is not None else None,
        "est_monthly_orders": [est_monthly_low, est_monthly_high] if basis == "12m" and fb else None,
        "midpoint_price": avg_price,
        "est_annual_gmv": [est_gmv_low, est_gmv_high] if basis == "12m" and est_gmv_low is not None else None,
        "baseline_tier": tier,
        "tier_basis": "12m" if current else "sku_only" if sku_count is not None else "unknown",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Parse Amazon seller URLs across all marketplaces and estimate seller scale."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_parse = sub.add_parser("parse", help="Parse one or more Amazon seller URLs or Seller IDs")
    p_parse.add_argument("targets", nargs="+", help="Amazon seller URL(s) or bare Seller ID(s)")
    p_parse.add_argument("--site", default="US", help="Default marketplace site for bare Seller IDs (default: US)")
    p_parse.add_argument("--json", action="store_true", help="Output JSON")

    p_est = sub.add_parser("estimate", help="Estimate order volume and seller tier deterministically")
    p_est.add_argument("--site", default="US", help="Marketplace site code (default: US)")
    p_est.add_argument("--feedback-12m", type=int, default=None, help="12-month seller feedback count")
    p_est.add_argument("--feedback-lifetime", type=int, default=None, help="Lifetime feedback fallback")
    p_est.add_argument("--sku-count", type=int, default=None, help="Visible SKU count")
    p_est.add_argument("--min-price", type=float, default=None, help="Minimum observed price")
    p_est.add_argument("--max-price", type=float, default=None, help="Maximum observed price")
    p_est.add_argument("--json", action="store_true", help="Output JSON")

    args = parser.parse_args(argv)

    try:
        if args.command == "parse":
            unique = {}
            for target in args.targets:
                parsed = parse_seller_target(target, default_site=args.site)
                row = unique.setdefault((parsed["site"], parsed["seller_id"]), parsed)
                row.setdefault("aliases", []).append(target)
            items = list(unique.values())
            payload = {
                "mode": "compare" if len(items) >= 2 else "single",
                "count": len(items),
                "input_count": len(args.targets),
                "sellers": items,
            }
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2))
            else:
                for item in items:
                    print(
                        f"{item['site']} | {item['seller_id']} | zip={item['default_zip']} | {item['profile_url']}"
                    )
            return 0

        if args.command == "estimate":
            res = estimate_seller_scale(
                site=args.site,
                feedback_12m=args.feedback_12m,
                feedback_lifetime=args.feedback_lifetime,
                sku_count=args.sku_count,
                min_price=args.min_price,
                max_price=args.max_price,
            )
            if args.json:
                print(json.dumps(res, ensure_ascii=False, allow_nan=False, indent=2))
            else:
                key = "est_lifetime_orders" if res["feedback_basis"] == "lifetime_fallback" else "est_annual_orders"
                span = "-".join(map(str, res[key])) if res[key] is not None else "unknown"
                print(
                    f"{res['site']} | tier={res['baseline_tier']} | {key}={span}"
                )
            return 0
    except (OverflowError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
