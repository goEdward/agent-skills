#!/usr/bin/env python3
"""Normalize Amazon listing links and resolve routing without network access.

Read one JSON object from stdin and write one JSON object to stdout. The input
supports ``marketplace`` (US/DE), ``mode`` (consensus_only/target_anchored),
``target_marked``, ``has_target_facts`` (usable seller evidence independent of URLs),
``target_language`` (en/de), and an ordered ``links`` array.
Each link supports ``url``, ``role`` (competitor/main/target), ``resolved_url``
for a browser-verified Amazon destination, ``page_read`` and ``child_asin`` from
visible page verification. Set supplied=true for an identifier attached to
provided content (also inferred from title, highlights or bullets). Missing
fields do not authorize fetching. Only explicit user requests set verify=true
per record. Use explicit_only=true for a limited request such as 'only #2'.
Top-level offline=true overrides all reads. Navigate only the
returned read_urls. Run once before fetch for canonical URL deduplication
and proposed routing, and again after fetching so selected child ASINs and
marketplace are verified. A page-derived ``child_asin`` is accepted only when
``page_read`` is true. ``needs_more_competitors`` and ``needs_target`` are
blocking intake questions and must be handled before listing generation.
"""

from __future__ import annotations

import json
import re
import sys
from urllib.parse import urlsplit


MARKETPLACES = {"US": ("amazon.com", "en_US"), "DE": ("amazon.de", "de_DE")}
HOST_MARKETS = {
    name: marketplace
    for marketplace, (host, _) in MARKETPLACES.items()
    for name in (host, f"www.{host}", f"m.{host}")
}
SHORT_HOSTS = {"a.co", "amzn.to", "amzn.eu"}
ASIN = re.compile(r"[A-Z0-9]{10}", re.I)
PRODUCT_PATH = re.compile(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?=/|$)", re.I)
SHORT_PATH = re.compile(r"/(?:d/)?[A-Za-z0-9_-]+/?")
ROLES = ("competitor", "main", "target")
MODES = ("consensus_only", "target_anchored")


def public_link(value, default_marketplace="US"):
    """Return a query-free URL, optional marketplace, and optional path ASIN.

    A bare ASIN is mapped to the explicit/default marketplace product URL.
    """
    if not isinstance(value, str):
        return None
    value = value.strip()
    if ASIN.fullmatch(value):
        if default_marketplace not in MARKETPLACES:
            return None
        host = MARKETPLACES[default_marketplace][0]
        return f"https://www.{host}/dp/{value.upper()}", default_marketplace, value.upper()
    try:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or url.username or url.password or url.port:
            return None
    except ValueError:
        return None
    host = url.hostname
    marketplace = HOST_MARKETS.get(host)
    if marketplace and (product := PRODUCT_PATH.search(url.path)):
        asin = product[1].upper()
        return f"https://www.{MARKETPLACES[marketplace][0]}/dp/{asin}", marketplace, asin
    if host in SHORT_HOSTS and SHORT_PATH.fullmatch(url.path):
        return f"https://{host}{url.path.rstrip('/')}", None, None
    return None


def link_record(item, number, default_marketplace="US"):
    original = public_link(item.get("url"), default_marketplace)
    if original is None:
        return None
    if "resolved_url" in item:
        resolved = public_link(item["resolved_url"], default_marketplace)
        if resolved is None or resolved[1] is None:
            return None
    else:
        resolved = original
    url, marketplace, requested_asin = resolved
    page_read = item.get("page_read") is True and marketplace is not None
    child_asin = item.get("child_asin", "")
    if not isinstance(child_asin, str) or (child_asin and not ASIN.fullmatch(child_asin)):
        raise ValueError(f"link {number}: invalid confirmed child ASIN")
    child_asin = child_asin if page_read else ""
    role = item.get("role", "main" if number == 1 else "competitor")
    if role not in ROLES:
        raise ValueError(f"link {number}: unknown role")
    read_url = url
    if marketplace is not None:
        read_url += f"?language={MARKETPLACES[marketplace][1]}"
    return {
        "numbers": [number], "role": role, "url": url, "read_url": read_url,
        "marketplace": marketplace, "requested_asin": original[2],
        "child_asin": child_asin or None, "page_read": page_read,
    }


def decide_marketplace(explicit, target_language, links):
    if explicit is not None:
        if explicit not in MARKETPLACES:
            raise ValueError(f"unsupported marketplace: {explicit}")
        return explicit, "explicit"
    target_markets = {item["marketplace"] for item in links if item["role"] == "target" and item["page_read"]}
    if len(target_markets) == 1:
        return target_markets.pop(), "target_page"
    if target_language == "de":
        return "DE", "target_original"
    if target_language == "en":
        return "US", "target_original"
    source_markets = {item["marketplace"] for item in links if item["marketplace"]}
    if source_markets == {"DE"} and any(item["page_read"] for item in links):
        return "DE", "german_pages"
    return "US", "default"


def flag(data, key):
    value = data.get(key, False)
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be a boolean")
    return value


def plan(data):
    inputs = data.get("links", [])
    offline = flag(data, "offline")
    explicit_only = flag(data, "explicit_only")
    explicit_mode = data.get("mode")
    if explicit_mode is not None and explicit_mode not in MODES:
        raise ValueError(f"unknown mode: {explicit_mode}")
    seller_facts = data.get("has_target_facts") is True
    target_marked = seller_facts or data.get("target_marked") is True or any(
        item.get("role") == "target" for item in inputs)
    mode = explicit_mode or ("target_anchored" if target_marked else "consensus_only")
    groups = {}
    unreadable_urls = []
    for number, item in enumerate(inputs, 1):
        record = link_record(item, number, data.get("marketplace", "US"))
        if record is None:
            unreadable_urls.append(number)
            continue
        record["supplied"] = flag(item, "supplied") or any(
            item.get(key) for key in ("title", "highlights", "bullets", "description", "specs"))
        record["verify"] = flag(item, "verify")
        key = (record["marketplace"], record["child_asin"] or record["url"].rsplit("/", 1)[-1])
        if record["marketplace"] is None:
            key = record["url"]
        existing = groups.get(key)
        if existing is None:
            groups[key] = record
            continue
        preferred = record if record["page_read"] and not existing["page_read"] else existing
        for field in ("supplied", "verify"):
            preferred[field] = existing[field] or record[field]
        preferred["numbers"] = existing["numbers"] + record["numbers"]
        preferred["role"] = max((existing["role"], record["role"]), key=ROLES.index)
        groups[key] = preferred
    links = list(groups.values())
    read_urls = []
    for item in links:
        if offline or ((explicit_only or item["supplied"]) and not item["verify"]):
            item["read_url"] = None
        elif not item["page_read"]:
            read_urls.append(item["read_url"])
    if not any(item["role"] == "main" for item in links):
        for item in links:
            if item["role"] == "competitor":
                item["role"] = "main"
                break
    target_language = data.get("target_language") if target_marked else None
    page_sources = [item for item in links if item["page_read"] or item["read_url"]]
    marketplace, reason = decide_marketplace(data.get("marketplace"), target_language, page_sources)
    competitor_count = sum(item["role"] != "target" for item in links)
    has_target = seller_facts or any(item["role"] == "target" and item["page_read"] for item in links)
    needs_more_competitors = mode == "consensus_only" and not has_target and competitor_count < 2
    needs_target = mode == "target_anchored" and not has_target
    return {"mode": mode, "marketplace": marketplace, "marketplace_reason": reason,
            "links": links, "read_urls": read_urls, "unreadable_urls": unreadable_urls,
            "needs_more_competitors": needs_more_competitors, "needs_target": needs_target}


if __name__ == "__main__":
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        print(json.dumps(plan(data), ensure_ascii=True))
    except (AttributeError, TypeError, ValueError) as error:
        sys.exit(str(error))
