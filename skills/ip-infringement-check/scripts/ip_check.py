#!/usr/bin/env python3
"""
Zero-cost, zero-API-key IP infringement pre-screening CLI.
Uses official public/keyless endpoints:
  1. USPTO Trademark Search (keyless dynamic discovery via configuration.json)
  2. Google Patents XHR (global Design & Utility patents + assignee reverse lookup)
  3. US Copyright Office Public Records API (VA / TX registrations)
  4. Direct verification URLs (WIPO, EUIPO, TMview, USPTO, Google Lens)

Standard library only (Python 3.9+), cross-platform (macOS / Windows / Linux).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import html
import functools
import math
import unicodedata
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

USPTO_TM_CONFIG_URL = "https://tmsearch.uspto.gov/configuration.json"
USPTO_TM_FALLBACK_ROOT = "https://tmsearch.uspto.gov/prod-stage-v1-0-0/"
USPTO_PPUBS_BASE = "https://ppubs.uspto.gov"
GOOGLE_PATENTS_XHR = "https://patents.google.com/xhr/query"
GOOGLE_PATENTS_IMG_BASE = "https://patentimages.storage.googleapis.com/"
US_COPYRIGHT_API = (
    "https://api.publicrecords.copyright.gov/search_service_external/simple_search_dsl"
)

STOPWORDS = {
    "a", "an", "the", "for", "with", "and", "or", "of", "in", "on", "to", "by",
    "at", "from", "up", "out", "into", "over", "under", "set", "pack", "pcs",
    "pc", "piece", "pieces", "new", "hot", "best", "pro", "plus", "mini", "max",
    "ultra", "super", "high", "quality", "heavy", "duty", "large", "small",
    "medium", "big", "inch", "inches", "cm", "mm", "oz", "lb", "black", "white",
    "red", "blue", "green", "pink", "gray", "grey", "silver", "gold", "bronze",
    "antique", "vintage", "retro", "classic", "clear", "transparent", "home",
    "kitchen", "office", "car", "travel", "outdoor", "indoor", "portable",
    "foldable", "adjustable", "universal", "compatible", "holder", "stand",
    "mount", "case", "cover", "bag", "box", "rack", "hook", "light", "led",
    "usb", "kit", "tool", "tools", "gift", "gifts", "present", "presents",
    "men", "women", "him", "her", "dad", "mom", "husband", "wife", "father",
    "fathers", "mother", "birthday", "christmas", "xmas", "valentine", "holiday",
    "party", "wedding", "kids", "baby", "dog", "cat", "pet", "waterproof",
    "silicone", "plastic", "metal", "steel", "stainless", "aluminum", "zinc",
    "alloy", "brass", "copper", "wood", "wooden", "leather", "glass", "velvet",
    "magnetic", "wireless", "rechargeable", "electric", "smart", "auto",
    "automatic", "manual", "multi", "function", "multifunction", "use", "used",
    "using", "easy", "quick", "smooth", "ergonomic", "durable", "unique",
    "funny", "novelty", "cool", "cute", "creative", "perfect", "ideal", "great",
    "themed", "theme", "install", "storage", "organizer", "shelf", "phone",
    "base", "desk", "table", "wall", "clip", "strap", "ring", "cable",
    "charger", "charging", "adapter", "screen", "display", "battery", "power",
    "style", "design", "size", "color", "model", "version", "type", "grade",
    "bottle", "opener", "openers", "cap", "beer", "wine", "bar", "barware",
    "sports", "sport", "sporty", "tennis", "golf", "baseball", "football",
    "soccer", "basketball", "racket", "racquet", "club", "ball", "coach",
    "player", "players", "lovers", "lover", "fans", "fan", "enthusiasts",
    "bbq", "camping", "keychain", "accessory", "accessories", "gadget", "gadgets",
}

# High-signal figurative/decorative carriers prone to disguised character/franchise IP
VISUAL_IP_CATEGORY_KEYWORDS = {
    "crochet", "amigurumi", "plush", "plushie", "plushies", "doll", "dolls",
    "figurine", "figurines", "statue", "statues", "sculpture", "sculptures",
    "bobblehead", "bobbleheads", "coaster", "coasters", "sticker", "stickers",
    "keychain", "keychains", "ornament", "ornaments", "tapestry", "tapestries",
    "poster", "posters",
}

_STATE_LOCK = threading.Lock()
_PPUBS_SESSION_LOCK = threading.Lock()
_GP_PROBE_LOCK = threading.Lock()
_GP_CIRCUIT_BROKEN = False
_GP_PROBE_STATE = "unknown"  # "unknown" | "ok" | "broken"
_TM_ROOT_CACHE: Optional[str] = None
_PPUBS_SESSION_CACHE: Optional[Tuple[str, int]] = None


def reset_runtime_caches() -> None:
    """Reset process-level caches (primarily for unit tests)."""
    global _GP_CIRCUIT_BROKEN, _GP_PROBE_STATE, _TM_ROOT_CACHE, _PPUBS_SESSION_CACHE
    with _STATE_LOCK:
        _GP_CIRCUIT_BROKEN = False
        _GP_PROBE_STATE = "unknown"
        _TM_ROOT_CACHE = None
        _PPUBS_SESSION_CACHE = None


def http_request(
    url: str,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: int = 10,
    retries: int = 1,
    retry_on_503: bool = True,
) -> Tuple[int, str, Optional[str]]:
    """Fetch URL with urllib first, falling back to system curl with automatic retry on transient TLS/EOF errors."""
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)

    last_err: Optional[str] = None
    for attempt in range(max(1, retries + 1)):
        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "ignore")
                return resp.status, raw, None
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", "ignore") if exc.fp else ""
            if retry_on_503 and exc.code in (429, 502, 503, 504) and attempt < retries:
                time.sleep(0.35 * (attempt + 1))
                last_err = f"HTTP {exc.code}: {exc.reason}"
                continue
            return exc.code, err_body, f"HTTP {exc.code}: {exc.reason}"
        except Exception as urllib_err:
            curl_bin = shutil.which("curl")
            if not curl_bin:
                last_err = str(urllib_err)
                if attempt < retries:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                return 0, "", last_err
            cmd = [curl_bin, "-sS", "--max-time", str(timeout), "-X", method]
            for k, v in req_headers.items():
                cmd.extend(["-H", f"{k}: {v}"])
            if body is not None:
                cmd.extend(["--data-binary", body.decode("utf-8", "ignore")])
            cmd.extend(["--write-out", "\\n%{http_code}", url])
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 3)
                if proc.returncode == 0 and proc.stdout:
                    raw, _, code = proc.stdout.rpartition("\n")
                    if not re.fullmatch(r"[1-5][0-9]{2}", code):
                        return 0, "", "Missing HTTP status"
                    status = int(code)
                    if retry_on_503 and status in (429, 502, 503, 504) and attempt < retries:
                        time.sleep(0.35 * (attempt + 1))
                        continue
                    return status, raw, None if 200 <= status < 300 else f"HTTP {code}"
                last_err = proc.stderr.strip() or str(urllib_err)
            except Exception as curl_err:
                last_err = f"urllib={urllib_err}; curl={curl_err}"
            if attempt < retries:
                time.sleep(0.4 * (attempt + 1))
                continue
    return 0, "", last_err or "Request failed"


def strip_html(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", html.unescape(cleaned)).strip()


def discover_uspto_tm_root(timeout: int = 8) -> str:
    global _TM_ROOT_CACHE
    with _STATE_LOCK:
        if _TM_ROOT_CACHE:
            return _TM_ROOT_CACHE
    status, raw, _ = http_request(USPTO_TM_CONFIG_URL, timeout=timeout, retries=1)
    root = USPTO_TM_FALLBACK_ROOT
    if status == 200 and raw:
        try:
            cfg = json.loads(raw)
            cand = str(cfg.get("serviceUrlSearchElastic") or "").strip()
            if cand.startswith("https://tmsearch.uspto.gov/"):
                root = cand if cand.endswith("/") else cand + "/"
        except json.JSONDecodeError:
            pass
    with _STATE_LOCK:
        _TM_ROOT_CACHE = root
    return root


def normalize_nice_class(nice_class: Optional[str]) -> Optional[str]:
    """Normalize a Nice classification input like '21', '021', 'IC 021' to 3-digit '021'."""
    if nice_class is None or nice_class == "":
        return None
    m = re.fullmatch(r"(?:IC\s*)?([0-9]{1,3})", str(nice_class).strip(), re.I)
    if not m or not 1 <= int(m.group(1)) <= 45:
        raise ValueError("Expected one Nice class (1–45)")
    return f"{int(m.group(1)):03d}"


def normalize_mark_key(text: str) -> str:
    """Normalize mark text for exact wordmark comparison (alphanumeric lowercase)."""
    return "".join(ch for ch in unicodedata.normalize("NFC", text or "").casefold() if ch.isalnum())


def expand_brand_variants(term: str) -> List[str]:
    """Expand punctuated/hyphenated brand marks (e.g., MR.BARWARE -> MR.BARWARE, MR BARWARE, MRBARWARE)."""
    raw = (term or "").strip()
    if not raw:
        return []
    variants: List[str] = [raw]
    if re.search(r"[.\-_/&]", raw):
        spaced = re.sub(r"[.\-_/&]+", " ", raw)
        spaced = re.sub(r"\s+", " ", spaced).strip()
        compact = re.sub(r"[^A-Za-z0-9]", "", raw).strip()
        for cand in (spaced, compact):
            if cand and cand.lower() not in {v.lower() for v in variants}:
                variants.append(cand)
    return variants


def expand_owner_variants(owner: str) -> List[str]:
    """Expand USPTO owner names (e.g., 'Alice Smith' -> ['Alice Smith', 'Smith, Alice'])."""
    raw = re.sub(r"\s+", " ", (owner or "").strip())
    if not raw:
        return []
    variants: List[str] = [raw]
    corp_hints = {
        "llc", "inc", "corp", "corporation", "ltd", "limited", "co", "company",
        "gmbh", "sa", "plc", "technologies", "technology", "innovations", "group",
        "trading", "electronics", "gong", "si", "you", "xian", "ke", "ji",
    }
    if "," in raw:
        parts = [p.strip() for p in raw.split(",", 1)]
        if len(parts) == 2 and parts[0] and parts[1] and len(parts[0].split()) == 1 and len(parts[1].split()) == 1:
            flipped = f"{parts[1]} {parts[0]}"
            if flipped.lower() not in {v.lower() for v in variants}:
                variants.append(flipped)
    else:
        words = raw.split()
        if len(words) == 2 and all(w.isalpha() and w.lower() not in corp_hints for w in words):
            flipped = f"{words[1]}, {words[0]}"
            if flipped.lower() not in {v.lower() for v in variants}:
                variants.append(flipped)
    return variants


def build_uspto_tm_query(
    term: str,
    owner: Optional[str] = None,
    live_only: bool = True,
    exact: bool = True,
    nice_class: Optional[str] = None,
    goods: Optional[str] = None,
) -> str:
    parts: List[str] = []
    if term:
        variants = expand_brand_variants(term) if exact else [term.strip()]
        if exact:
            if len(variants) == 1:
                escaped = variants[0].replace('"', '\\"')
                parts.append(f'CM:"{escaped}"')
            else:
                or_clause = " OR ".join(f'CM:"{v.replace(chr(34), chr(92)+chr(34))}"' for v in variants)
                parts.append(f"({or_clause})")
        else:
            escaped = term.replace('"', '\\"').strip()
            parts.append(f"CM:({escaped})")
    if owner:
        owner_variants = expand_owner_variants(owner)
        if len(owner_variants) == 1:
            escaped_owner = owner_variants[0].replace('"', '\\"')
            parts.append(f'ON:"{escaped_owner}"')
        else:
            or_clause = " OR ".join(f'ON:"{v.replace(chr(34), chr(92)+chr(34))}"' for v in owner_variants)
            parts.append(f"({or_clause})")
    ic_norm = normalize_nice_class(nice_class)
    if ic_norm:
        parts.append(f"IC:{ic_norm}")
    goods_clean = re.sub(r"\s+", " ", (goods or "").strip())
    if goods_clean:
        escaped_goods = goods_clean.replace('"', '\\"')
        if " " in goods_clean:
            parts.append(f'GS:"{escaped_goods}"')
        else:
            g_tok = goods_clean.rstrip("*")
            parts.append(f"GS:{g_tok}*")
    if live_only:
        parts.append("LD:true")
    return " AND ".join(parts) if parts else "LD:true"


def _pick_goods_services_summary(
    gs_list: List[str], ic_norm: Optional[str] = None, max_len: int = 600
) -> str:
    """Return full matching-class goods/services text instead of blindly slicing gs[0][:220]."""
    if not gs_list:
        return ""
    if ic_norm:
        pat = re.compile(rf"\bIC\s*0*{re.escape(ic_norm.lstrip('0') or '0')}\b", re.IGNORECASE)
        matched = [g for g in gs_list if pat.search(g)]
        if matched:
            return " | ".join(matched)[:max_len]
    return " | ".join(gs_list)[:max_len]


def _format_tm_status_short(status: str, alive: Optional[bool] = None) -> str:
    """Compact human-readable status label highlighting pending NOA / dead records."""
    raw = (status or "").strip()
    up = raw.upper()
    if alive is False or any(k in up for k in ("ABANDONED", "CANCELLED", "EXPIRED", "DEAD")):
        return f"已失效 ({raw})" if raw else "已失效"
    if "NOTICE OF ALLOWANCE" in up:
        return "⚠️ 已核准待下证 (NOA)"
    if "REGISTERED AND RENEWED" in up:
        return "已注册并续展"
    if "SECTION 8" in up and "15" in up:
        return "已注册 (Sec 8&15)"
    if up == "REGISTERED":
        return "已注册"
    if "NEW APPLICATION" in up:
        return "新申请未分配审查员"
    if "SUSPEND" in up:
        return "审查中止/暂缓"
    return raw or ("LIVE" if alive else "状态待核实")


def _validated_response(source):
    """Keep malformed service replies isolated from other evidence."""
    def wrap(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError) as exc:
                return {"source": source, "ok": False, "error": f"Invalid response or query: {exc}",
                        "total": 0, "items": [], "query": (args[0] if args else kwargs.get("query") or kwargs.get("term", ""))}
        return run
    return wrap


def _count(data, key):
    if not isinstance(data, dict) or data.get("error") or data.get("errors"):
        raise ValueError("unexpected service response")
    n = data.get(key)
    if not re.fullmatch("[0-9]+", str(n)):
        raise ValueError(f"invalid {key}")
    return int(n)


def _records(data, key, total):
    records = data[key]
    if not isinstance(records, list) or bool(total) != bool(records) or any(not isinstance(r, dict) or not r for r in records):
        raise ValueError(f"inconsistent {key}")
    return records


def _section(data, key):
    if data.get("error") or data.get("errors"):
        raise ValueError("service returned an error")
    return data[key]


@_validated_response("USPTO Trademark Search")
def search_uspto_trademarks(
    term: str = "",
    owner: Optional[str] = None,
    live_only: bool = True,
    exact: bool = True,
    nice_class: Optional[str] = None,
    goods: Optional[str] = None,
    exact_only: bool = False,
    include_dead_fallback: bool = False,
    limit: int = 10,
    service_root: Optional[str] = None,
) -> Dict[str, Any]:
    if exact_only and not term.strip():
        raise ValueError("exact-only requires a term")
    normalize_nice_class(nice_class)
    root = service_root or discover_uspto_tm_root()
    endpoint = root.rstrip("/") + "/tmsearch"
    ic_norm = normalize_nice_class(nice_class)
    qs = build_uspto_tm_query(
        term=term,
        owner=owner,
        live_only=live_only,
        exact=exact,
        nice_class=ic_norm,
        goods=goods,
    )
    # Fetch enough candidates so standalone exact wordmarks are not buried behind compound marks.
    if term and (exact or exact_only):
        fetch_size = max(1, min(max(limit, 50), 100))
    else:
        fetch_size = max(1, min(max(limit, 8 if term else limit), 50))
    payload = {
        "query": {"bool": {"must": [{"query_string": {"query": qs}}]}},
        "size": fetch_size,
        "from": 0,
    }
    status, raw, err = http_request(
        endpoint,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        body=json.dumps(payload).encode("utf-8"),
    )
    if err or status != 200:
        return {
            "source": "USPTO Trademark Search",
            "query": qs,
            "ok": False,
            "error": err or f"HTTP {status}",
            "total": 0,
            "exact_match_count": 0,
            "exact_match_count_is_sample": False,
            "fetched_count": 0,
            "items": [],
            "dead_items": [],
        }
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {
            "source": "USPTO Trademark Search",
            "query": qs,
            "ok": False,
            "error": f"Invalid JSON: {exc}",
            "total": 0,
            "exact_match_count": 0,
            "exact_match_count_is_sample": False,
            "fetched_count": 0,
            "items": [],
            "dead_items": [],
        }

    term_key = normalize_mark_key(term)
    hits_block = _section(data, "hits")
    total = _count(hits_block, "totalValue")
    raw_hits = _records(hits_block, "hits", total)
    # If total exceeds initial fetch and can fit within 100, do one wider refetch to avoid dropping exact marks.
    if term and (exact or exact_only) and total > len(raw_hits) and fetch_size < 100:
        refetch_size = min(total, 100)
        payload["size"] = refetch_size
        st2, raw2, err2 = http_request(
            endpoint,
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            body=json.dumps(payload).encode("utf-8"),
        )
        if not err2 and st2 == 200:
            try:
                data2 = json.loads(raw2)
                hb2 = _section(data2, "hits")
                count2 = _count(hb2, "totalValue")
                hits2 = _records(hb2, "hits", count2)
                if len(hits2) >= len(raw_hits):
                    raw_hits, total = hits2, count2
            except (ValueError, TypeError, AttributeError, KeyError):
                pass

    parsed_items: List[Dict[str, Any]] = []
    for h in raw_hits:
        src = h["source"]
        if not isinstance(src, dict) or not src:
            raise ValueError("invalid trademark record")
        serial = str(h.get("id") or src.get("serialNumber") or "")
        reg_num = str(src.get("registrationNumber") or "")
        owners = src.get("ownerName") or src.get("owners") or []
        if isinstance(owners, str):
            owners = [owners]
        elif isinstance(owners, list):
            owners = [
                o.get("name", str(o)) if isinstance(o, dict) else str(o) for o in owners
            ]
        ic_raw = src.get("internationalClass") or []
        if isinstance(ic_raw, str):
            ic_raw = [ic_raw]
        classes = [str(c) for c in ic_raw[:12]]
        gs = src.get("goodsAndServices") or []
        if isinstance(gs, str):
            gs = [gs]
        gs_all = [str(g) for g in gs if str(g).strip()]
        wordmark = src.get("wordmark") or src.get("markIdentification") or ""
        is_exact_wm = bool(term_key and normalize_mark_key(wordmark) == term_key)
        is_ic_match = bool(
            ic_norm and any(normalize_nice_class(c) == ic_norm for c in classes)
        )
        parsed_items.append(
            {
                "serial_number": serial,
                "registration_number": reg_num,
                "wordmark": wordmark,
                "exact_wordmark": is_exact_wm,
                "class_match": is_ic_match,
                "alive": bool(src.get("alive")),
                "status": src.get("status") or src.get("statusDescription") or "",
                "owners": owners[:3],
                "classes": classes,
                "filed_date": str(src.get("filedDate") or "")[:10],
                "registration_date": str(src.get("registrationDate") or "")[:10],
                "goods_services": _pick_goods_services_summary(gs_all, ic_norm=ic_norm, max_len=600),
                "goods_services_all": gs_all,
                "tsdr_url": f"https://tsdr.uspto.gov/#caseNumber={serial}&caseSearchType=US_APPLICATION&caseType=DEFAULT&searchType=statusSearch"
                if serial
                else "",
            }
        )

    # Prioritize exact standalone wordmarks, matching Nice class, and alive records
    parsed_items.sort(
        key=lambda it: (
            not it.get("exact_wordmark", False),
            not it.get("class_match", False),
            not it.get("alive", False),
        )
    )
    exact_items_all = [it for it in parsed_items if it.get("exact_wordmark")]
    exact_match_count = len(exact_items_all)
    is_sample = bool(total > len(raw_hits))
    filtered_items = exact_items_all if exact_only else parsed_items
    items = filtered_items[:limit]

    dead_items: List[Dict[str, Any]] = []
    if include_dead_fallback and live_only and total == 0 and (term or owner):
        dead_res = search_uspto_trademarks(
            term=term,
            owner=owner,
            live_only=False,
            exact=exact,
            nice_class=None,
            goods=goods,
            exact_only=exact_only,
            include_dead_fallback=False,
            limit=3,
            service_root=root,
        )
        if dead_res.get("ok") and dead_res.get("items"):
            dead_items = [it for it in dead_res["items"] if not it.get("alive")]

    return {
        "source": "USPTO Trademark Search",
        "query": qs,
        "ok": True,
        "error": None,
        "total": total,
        "exact_match_count": exact_match_count,
        "exact_match_count_is_sample": is_sample,
        "fetched_count": len(raw_hits),
        "items": items,
        "exact_items": exact_items_all if (term and exact and len(exact_items_all) > len(items)) else [],
        "dead_items": dead_items,
    }


def extract_candidate_trademark_terms(text: str, max_terms: int = 12) -> List[str]:
    """Extract distinctive brand-like tokens (dotted/ALL-CAPS/CamelCase/non-generic) from a Listing."""
    if not text:
        return []
    # Keep dotted/hyphenated brand tokens like MR.BARWARE intact before generic splitting
    tokens = [t for t in re.findall(r"[^\W_][^\W_'.-]*(?:['.-][^\W_]+)*", unicodedata.normalize("NFC", text)) if any(c.isalpha() for c in t)]
    seen = set()
    candidates: List[str] = []

    def _clean_tok(raw: str) -> str:
        return raw.strip("'.-")

    # First pass: dotted brands, ALL-CAPS, or CamelCase tokens (high brand-name signal)
    for raw_tok in tokens:
        tok = _clean_tok(raw_tok)
        low = tok.lower()
        if len(low) < 2 or low in STOPWORDS or low in seen:
            continue
        is_dotted_brand = "." in tok and any(c.isalpha() for c in tok)
        is_all_caps = tok.isupper() or tok[0].isdigit()
        is_camel = bool(re.search(r"[a-z][A-Z]", tok))
        if is_dotted_brand or is_all_caps or is_camel:
            seen.add(low)
            candidates.append(tok)

    # Second pass: remaining non-stopword tokens (skip short/common fragments)
    for raw_tok in tokens:
        tok = _clean_tok(raw_tok)
        low = tok.lower()
        if (len(low) < 4 and not tok.istitle() and tok.isascii()) or low in STOPWORDS or low in seen:
            continue
        # Skip possessive endings like Father's
        if low.endswith("'s") and low[:-2] in STOPWORDS:
            continue
        seen.add(low)
        candidates.append(tok)
        if len(candidates) >= max_terms:
            break

    return candidates[:max_terms]


def build_google_patents_query(
    query: str = "",
    country: str = "US",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
    limit: int = 10,
) -> str:
    params: List[str] = []
    if query:
        q_clean = urllib.parse.quote_plus(query.strip())
        params.append(f"q=({q_clean})")
    if assignee:
        a_clean = urllib.parse.quote_plus(assignee.strip())
        params.append(f"assignee={a_clean}")
    if country and country.upper() != "ALL":
        params.append(f"country={urllib.parse.quote_plus(country.upper())}")
    if patent_type and patent_type.upper() in ("DESIGN", "PATENT"):
        params.append(f"type={patent_type.upper()}")
    if after_year:
        params.append(f"after=priority:{after_year}0101")
    params.append(f"num={max(1, min(limit, 30))}")
    return "&".join(params)


@_validated_response("Google Patents")
def search_google_patents(
    query: str = "",
    country: str = "US",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
    limit: int = 10,
) -> Dict[str, Any]:
    global _GP_CIRCUIT_BROKEN, _GP_PROBE_STATE
    inner_qs = build_google_patents_query(
        query=query,
        country=country,
        patent_type=patent_type,
        assignee=assignee,
        after_year=after_year,
        limit=limit,
    )
    url = f"{GOOGLE_PATENTS_XHR}?url={urllib.parse.quote(inner_qs, safe='')}&exp="

    def _skipped_res() -> Dict[str, Any]:
        return {
            "source": "Google Patents",
            "query": inner_qs,
            "ok": False,
            "error": "Skipped (Google Patents rate-limited in this run)",
            "total": 0,
            "items": [],
        }

    with _STATE_LOCK:
        if _GP_CIRCUIT_BROKEN or _GP_PROBE_STATE == "broken":
            return _skipped_res()
        need_single_flight = _GP_PROBE_STATE == "unknown"

    if need_single_flight:
        with _GP_PROBE_LOCK:
            with _STATE_LOCK:
                if _GP_CIRCUIT_BROKEN or _GP_PROBE_STATE == "broken":
                    return _skipped_res()
                still_unknown = _GP_PROBE_STATE == "unknown"
            if still_unknown:
                status, raw, err = http_request(
                    url, headers={"Accept": "application/json"}, timeout=8, retries=0, retry_on_503=False
                )
                with _STATE_LOCK:
                    if status in (429, 503):
                        _GP_CIRCUIT_BROKEN = True
                        _GP_PROBE_STATE = "broken"
                    elif status == 200 and not err:
                        _GP_PROBE_STATE = "ok"
            else:
                status, raw, err = http_request(
                    url, headers={"Accept": "application/json"}, timeout=8, retries=0, retry_on_503=False
                )
    else:
        status, raw, err = http_request(
            url, headers={"Accept": "application/json"}, timeout=8, retries=0, retry_on_503=False
        )

    if status in (429, 503):
        with _STATE_LOCK:
            _GP_CIRCUIT_BROKEN = True
            _GP_PROBE_STATE = "broken"
    if err or status != 200:
        return {
            "source": "Google Patents",
            "query": inner_qs,
            "ok": False,
            "error": err or f"HTTP {status}",
            "total": 0,
            "items": [],
        }
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {
            "source": "Google Patents",
            "query": inner_qs,
            "ok": False,
            "error": f"Invalid JSON: {exc}",
            "total": 0,
            "items": [],
        }

    results = _section(data, "results")
    total = _count(results, "total_num_results")
    clusters = _records(results, "cluster", total)
    items: List[Dict[str, Any]] = []
    for cl in clusters:
        for res in _records(cl, "result", total):
            pat = res["patent"]
            if not pat.get("publication_number"):
                raise ValueError("missing patent publication number")
            pub_num = str(pat.get("publication_number") or "")
            thumb = str(pat.get("thumbnail") or "")
            pdf = str(pat.get("pdf") or "")
            items.append(
                {
                    "publication_number": pub_num,
                    "title": strip_html(str(pat.get("title") or "")),
                    "assignee": strip_html(str(pat.get("assignee") or "")),
                    "inventor": strip_html(str(pat.get("inventor") or "")),
                    "filing_date": str(pat.get("filing_date") or ""),
                    "grant_date": str(pat.get("grant_date") or ""),
                    "publication_date": str(pat.get("publication_date") or ""),
                    "snippet": strip_html(str(pat.get("snippet") or ""))[:220],
                    "patent_url": f"https://patents.google.com/patent/{pub_num}/en"
                    if pub_num
                    else "",
                    "thumbnail_url": f"{GOOGLE_PATENTS_IMG_BASE}{thumb}"
                    if thumb
                    else "",
                    "pdf_url": f"{GOOGLE_PATENTS_IMG_BASE}{pdf}" if pdf else "",
                }
            )
            if len(items) >= limit:
                break
        if len(items) >= limit:
            break

    return {
        "source": "Google Patents",
        "query": inner_qs,
        "ok": True,
        "error": None,
        "total": total,
        "items": items,
    }


def _ppubs_get_session(timeout: int = 10, retries: int = 2) -> Tuple[Optional[str], Optional[int], Optional[str]]:
    """Create or reuse process-wide anonymous USPTO PPUBS session (single-flight locked)."""
    global _PPUBS_SESSION_CACHE
    with _STATE_LOCK:
        if _PPUBS_SESSION_CACHE:
            return _PPUBS_SESSION_CACHE[0], _PPUBS_SESSION_CACHE[1], None
    with _PPUBS_SESSION_LOCK:
        with _STATE_LOCK:
            if _PPUBS_SESSION_CACHE:
                return _PPUBS_SESSION_CACHE[0], _PPUBS_SESSION_CACHE[1], None
        curl_bin = shutil.which("curl")
        url = f"{USPTO_PPUBS_BASE}/api/users/me/session"
        last_err = "Failed to initialize PPUBS session"
        for attempt in range(max(1, retries + 1)):
            if curl_bin:
                try:
                    proc = subprocess.run(
                        [
                            curl_bin, "-sS", "-D", "-", "--max-time", str(timeout),
                            "-X", "POST", url,
                            "-H", "Content-Type: application/json",
                            "-H", f"User-Agent: {USER_AGENT}",
                            "-d", "-1",
                        ],
                        capture_output=True, text=True, timeout=timeout + 3,
                    )
                    if proc.returncode == 0 and proc.stdout:
                        hdr, sep, body = proc.stdout.partition("\r\n\r\n")
                        if not sep:
                            hdr, _, body = proc.stdout.partition("\n\n")
                        token = ""
                        for line in hdr.splitlines():
                            if line.lower().startswith("x-access-token:"):
                                token = line.split(":", 1)[1].strip()
                        data = json.loads(body)
                        case_id = int(data["userCase"]["caseId"])
                        if token and case_id:
                            with _STATE_LOCK:
                                _PPUBS_SESSION_CACHE = (token, case_id)
                            return token, case_id, None
                    last_err = proc.stderr.strip() or "Empty PPUBS session response"
                except Exception as exc:
                    last_err = str(exc)
            else:
                try:
                    req = urllib.request.Request(
                        url,
                        data=b"-1",
                        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        token = resp.headers.get("x-access-token") or resp.headers.get("X-Access-Token") or ""
                        data = json.loads(resp.read().decode("utf-8", "ignore"))
                        case_id = int(data["userCase"]["caseId"])
                        if token and case_id:
                            with _STATE_LOCK:
                                _PPUBS_SESSION_CACHE = (token, case_id)
                            return token, case_id, None
                        last_err = "Missing PPUBS session token or caseId"
                except Exception as exc:
                    last_err = str(exc)
            if attempt < retries:
                time.sleep(0.35 * (attempt + 1))
        return None, None, last_err


US_DESIGN_S1_START = 435713


def normalize_patent_number(raw_id: str) -> str:
    """Normalize US/PPUBS patent numbers for valid Google Patents URLs and cross-source dedup.

    Examples:
    - 'US D1158950 S' -> 'USD1158950S1' (USPTO switched design kind code S -> S1 from D435713 in 2001)
    - 'US-D984061-S'  -> 'USD984061S1'
    - 'US D435712 S'  -> 'USD435712S'   (pre-2001 design patents keep 'S')
    - 'D967086S1'     -> 'USD967086S1'
    """
    compact = re.sub(r"[\s-]+", "", (raw_id or "").strip()).upper()
    if not compact:
        return ""
    if not re.match(r"^[A-Z]{2}", compact):
        compact = "US" + compact
    m = re.match(r"^USD(\d+)(S1|S)?$", compact)
    if m:
        num = int(m.group(1))
        if num >= US_DESIGN_S1_START:
            return f"USD{m.group(1)}S1"
        return f"USD{m.group(1)}S"
    return compact


def parse_patent_page_media(html: str) -> Dict[str, Any]:
    """Extract representative full figure URLs, thumbnail URLs, and PDF URL from a Google Patents HTML page."""
    if not html:
        return {"full_images": [], "thumbnails": [], "pdf_url": ""}
    full_images: List[str] = []
    thumbnails: List[str] = []
    seen_full = set()
    seen_thumb = set()

    for m in re.finditer(
        r'<meta[^>]+itemprop="full"[^>]+content="(https://patentimages\.storage\.googleapis\.com/[^"]+\.png)"',
        html,
        re.I,
    ):
        u = m.group(1).strip()
        if u not in seen_full:
            seen_full.add(u)
            full_images.append(u)

    for m in re.finditer(
        r'<img[^>]+itemprop="thumbnail"[^>]+src="(https://patentimages\.storage\.googleapis\.com/[^"]+\.png)"',
        html,
        re.I,
    ):
        u = m.group(1).strip()
        if u not in seen_thumb:
            seen_thumb.add(u)
            thumbnails.append(u)

    pdf_match = re.search(
        r'https://patentimages\.storage\.googleapis\.com/[^\s"<>]+\.pdf',
        html,
        re.I,
    )
    return {
        "full_images": full_images,
        "thumbnails": thumbnails,
        "pdf_url": pdf_match.group(0) if pdf_match else "",
    }


HASHED_GP_IMG_RE = re.compile(
    r"^https://patentimages\.storage\.googleapis\.com/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{2}/",
    re.I,
)


def is_public_gp_image_url(url: str) -> bool:
    """Google Patents public bucket images use 3-segment hex hash paths; bare patent-ID paths are 403 placeholders."""
    return bool(url and HASHED_GP_IMG_RE.match(url.strip()))


def fetch_patent_media(patent_url: str, timeout: float = 6.0) -> Dict[str, Any]:
    """Fetch a single Google Patents detail page (1 GET, 0 extra HEADs); never retries on 429/503."""
    if not patent_url or "patents.google.com/patent/" not in patent_url:
        return {"image_url": "", "thumbnail_url": "", "pdf_url": "", "rate_limited": False}
    status, body, err = http_request(patent_url, timeout=int(max(3, round(timeout))), retries=0)
    if status in (429, 503):
        return {"image_url": "", "thumbnail_url": "", "pdf_url": "", "rate_limited": True}
    if (err or status != 200 or not body) and status not in (404, 410):
        # Single retry only for transient network blips, never for 404/429/503
        time.sleep(0.25)
        status, body, err = http_request(patent_url, timeout=int(max(3, round(timeout))), retries=0)
        if status in (429, 503):
            return {"image_url": "", "thumbnail_url": "", "pdf_url": "", "rate_limited": True}
    if err or status != 200 or not body:
        return {"image_url": "", "thumbnail_url": "", "pdf_url": "", "rate_limited": False}
    parsed = parse_patent_page_media(body)
    image_url = next((u for u in parsed["full_images"][:2] if is_public_gp_image_url(u)), "")
    thumb_url = next((u for u in parsed["thumbnails"][:2] if is_public_gp_image_url(u)), "")
    if not image_url and thumb_url:
        image_url = thumb_url
    if not thumb_url and image_url:
        thumb_url = image_url
    return {
        "image_url": image_url,
        "thumbnail_url": thumb_url,
        "pdf_url": parsed["pdf_url"],
        "rate_limited": False,
    }


def uspto_public_pdf_url(pub_num: str) -> str:
    """Return USPTO's keyless public PDF download URL for US design/utility grants (works even for newly granted 403 GP images)."""
    m_d = re.match(r"^USD(\d+)(?:S1|S)?$", (pub_num or "").strip().upper())
    if m_d:
        return f"https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/D{m_d.group(1)}"
    m_u = re.match(r"^US(\d{6,8})(?:B[12]|A)?$", (pub_num or "").strip().upper())
    if m_u:
        return f"https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/{m_u.group(1)}"
    return ""


def enrich_patent_images(
    pat_res: Optional[Dict[str, Any]],
    max_previews: int = -1,
    timeout: float = 6.0,
    total_budget_sec: float = 10.0,
    max_workers: int = 4,
) -> Optional[Dict[str, Any]]:
    """Concurrently enrich displayed design patents (<=4 workers + 429/503 circuit breaker + USPTO PDF fallback).

    - max_previews == 0: disabled
    - max_previews < 0: fetch for EVERY displayed patent (unless Google Patents has no public image, e.g., CN...S or 403 new grants)
    - max_previews > 0: fetch up to max_previews items
    """
    if not pat_res or not pat_res.get("ok") or max_previews == 0:
        return pat_res
    items = pat_res.get("items") or []
    if not items:
        return pat_res

    # Always attach keyless USPTO official PDF fallback for US grants (works even when GP image bucket returns 403/429)
    for it in items:
        if not it.get("pdf_url"):
            fallback_pdf = uspto_public_pdf_url(str(it.get("publication_number") or ""))
            if fallback_pdf:
                it["pdf_url"] = fallback_pdf

    target_limit = len(items) if max_previews < 0 else max_previews
    candidates: List[Dict[str, Any]] = []
    for it in items:
        pub = str(it.get("publication_number") or "").upper()
        url = str(it.get("patent_url") or "")
        # Skip CN design patents (Google Patents rarely hosts CNIPA design drawings)
        if re.match(r"^CN\d+S$", pub):
            continue
        if it.get("thumbnail_url") or it.get("image_url"):
            continue
        if url and "patents.google.com/patent/" in url:
            candidates.append(it)
        if max_previews > 0 and len(candidates) >= min(len(items), target_limit + 2):
            break

    if not candidates:
        return pat_res

    workers = max(1, min(max_workers, 4, len(candidates)))
    stop_event = threading.Event()

    def _guarded_fetch(idx: int, url: str) -> Dict[str, Any]:
        if stop_event.is_set():
            return {"image_url": "", "thumbnail_url": "", "pdf_url": "", "rate_limited": False}
        # Gentle stagger on queued batches after the first wave to stay polite to Google Patents
        if idx >= workers:
            time.sleep(0.12)
            if stop_event.is_set():
                return {"image_url": "", "thumbnail_url": "", "pdf_url": "", "rate_limited": False}
        return fetch_patent_media(url, timeout)

    ex = ThreadPoolExecutor(max_workers=workers)
    fut_map = {
        ex.submit(_guarded_fetch, idx, it["patent_url"]): it
        for idx, it in enumerate(candidates)
    }
    found = sum(1 for it in items if (it.get("thumbnail_url") or it.get("image_url")))
    try:
        for fut in as_completed(fut_map, timeout=total_budget_sec):
            it = fut_map[fut]
            try:
                media = fut.result()
            except Exception:
                continue
            if media.get("rate_limited"):
                stop_event.set()
                break
            if media.get("image_url"):
                it["image_url"] = media["image_url"]
            if media.get("thumbnail_url"):
                it["thumbnail_url"] = media["thumbnail_url"]
            if media.get("pdf_url"):
                it["pdf_url"] = media["pdf_url"]
            if media.get("thumbnail_url") or media.get("image_url"):
                found += 1
                if max_previews > 0 and found >= max_previews:
                    stop_event.set()
                    break
    except TimeoutError:
        stop_event.set()
    finally:
        stop_event.set()
        ex.shutdown(wait=False, cancel_futures=True)

    return pat_res


def build_ppubs_query(
    query: str = "",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
    broad: bool = False,
) -> str:
    """Build valid USPTO PPUBS BRS query (uses S.kd. for US Design Patents and 'NOT S.kd.' for Utility)."""
    parts: List[str] = []
    if query:
        clean_q = re.sub(r"[^A-Za-z0-9\s-]", " ", query).strip()
        words = [w for w in re.split(r"\s+", clean_q) if len(w) >= 2]
        if words:
            if broad:
                if patent_type.upper() == "PATENT":
                    # Utility patents have long specs; scope broad recall to title/abstract to avoid noise
                    parts.append("(" + " AND ".join(f"({w}.ti. OR {w}.ab.)" for w in words) + ")")
                else:
                    parts.append("(" + " AND ".join(f'"{w}"' for w in words) + ")")
            elif len(words) == 1:
                parts.append(f'("{words[0]}").ti.')
            else:
                parts.append("(" + " AND ".join(f"{w}.ti." for w in words) + ")")
    if assignee:
        clean_a = assignee.replace('"', "").strip()
        if clean_a:
            parts.append(f'("{clean_a}").as.')
    if after_year:
        parts.append(f"@pd>={after_year}0101")

    ptype = patent_type.upper()
    if ptype == "DESIGN":
        parts.append("S.kd.")
        return " AND ".join(parts)
    if ptype == "PATENT":
        base = " AND ".join(parts) if parts else "@pd>=19000101"
        return f"({base}) NOT S.kd."
    return " AND ".join(parts) if parts else "S.kd."


@_validated_response("USPTO PPUBS")
def _execute_ppubs_query(
    brs_q: str,
    patent_type: str,
    limit: int,
    token: str,
    case_id: int,
) -> Dict[str, Any]:
    sources = (
        [{"databaseName": "USPAT", "countryCodes": []}]
        if patent_type.upper() == "DESIGN"
        else [
            {"databaseName": "USPAT", "countryCodes": []},
            {"databaseName": "US-PGPUB", "countryCodes": []},
        ]
    )
    query_obj = {
        "caseId": case_id,
        "hl_snippets": "2",
        "op": "AND",
        "q": brs_q,
        "queryName": brs_q,
        "highlights": "1",
        "qt": "brs",
        "spellCheck": False,
        "viewName": "tile",
        "plurals": True,
        "britishEquivalents": True,
        "databaseFilters": sources,
        "searchType": 1,
        "ignorePersist": True,
        "userEnteredQuery": brs_q,
    }
    hdrs = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-Access-Token": token,
    }
    # Step 1: register query via /api/searches/counts and extract true total numResults
    c_status, c_raw, c_err = http_request(
        f"{USPTO_PPUBS_BASE}/api/searches/counts",
        method="POST",
        headers=hdrs,
        body=json.dumps(query_obj).encode("utf-8"),
        timeout=14,
    )
    if c_err or c_status != 200:
        return {
            "source": "USPTO PPUBS",
            "query": brs_q,
            "ok": False,
            "error": c_err or f"PPUBS counts HTTP {c_status}",
            "total": 0,
            "items": [],
        }

    counts = json.loads(c_raw)
    total_from_counts = _count(counts, "numResults")
    if type(counts["numResults"]) is not int:
        raise ValueError("Expected integer numResults")
    if total_from_counts == 0:
        return {
            "source": "USPTO PPUBS",
            "query": brs_q,
            "ok": True,
            "error": None,
            "total": 0,
            "items": [],
        }

    # Step 2: execute searchWithBeFamily
    search_payload = {
        "start": 0,
        "pageCount": max(1, min(limit, 30)),
        "sort": "date_publ desc",
        "docFamilyFiltering": "familyIdFiltering",
        "searchType": 1,
        "familyIdEnglishOnly": True,
        "familyIdFirstPreferred": "USPAT",
        "familyIdSecondPreferred": "US-PGPUB",
        "familyIdThirdPreferred": "FPRS",
        "showDocPerFamilyPref": "showEnglish",
        "queryId": 0,
        "tagDocSearch": False,
        "query": query_obj,
    }
    s_status, raw, s_err = http_request(
        f"{USPTO_PPUBS_BASE}/api/searches/searchWithBeFamily",
        method="POST",
        headers=hdrs,
        body=json.dumps(search_payload).encode("utf-8"),
        timeout=16,
    )
    if s_err or s_status != 200:
        return {
            "source": "USPTO PPUBS",
            "query": brs_q,
            "ok": False,
            "error": s_err or f"PPUBS search HTTP {s_status}",
            "total": 0,
            "items": [],
        }
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {
            "source": "USPTO PPUBS",
            "query": brs_q,
            "ok": False,
            "error": f"Invalid JSON: {exc}",
            "total": 0,
            "items": [],
        }

    total = max(total_from_counts, _count(data, "numFound"))
    items: List[Dict[str, Any]] = []
    for pat in _records(data, "patents", total)[:limit]:
        raw_id = str(pat.get("patentNumber") or pat.get("documentId") or "").strip()
        if not raw_id:
            raise ValueError("missing patent ID")
        pub_num = normalize_patent_number(raw_id)
        inv = pat.get("inventorName") or ""
        if isinstance(inv, list):
            inv = ", ".join(str(x) for x in inv[:3])
        asg = pat.get("assigneeName") or ""
        if isinstance(asg, list):
            asg = ", ".join(str(x) for x in asg[:3])
        filing_raw = pat.get("applicationFilingDate") or ""
        if isinstance(filing_raw, list):
            filing_raw = filing_raw[0] if filing_raw else ""
        publ_raw = pat.get("datePublished") or ""
        if isinstance(publ_raw, list):
            publ_raw = publ_raw[0] if publ_raw else ""
        items.append(
            {
                "publication_number": pub_num,
                "title": strip_html(str(pat.get("inventionTitle") or "")),
                "assignee": strip_html(str(asg)) or strip_html(str(inv)),
                "inventor": strip_html(str(inv)),
                "filing_date": str(filing_raw)[:10],
                "grant_date": str(publ_raw)[:10],
                "publication_date": str(publ_raw)[:10],
                "snippet": "",
                "patent_url": f"https://patents.google.com/patent/{pub_num}/en"
                if pub_num
                else "",
                "thumbnail_url": "",
                "pdf_url": "",
            }
        )

    return {
        "source": "USPTO PPUBS",
        "query": brs_q,
        "ok": True,
        "error": None,
        "total": total,
        "items": items,
    }


def search_uspto_ppubs(
    query: str = "",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
    limit: int = 10,
) -> Dict[str, Any]:
    brs_q = build_ppubs_query(
        query=query, patent_type=patent_type, assignee=assignee, after_year=after_year, broad=False
    )
    token, case_id, err = _ppubs_get_session()
    if err or not token or not case_id:
        return {
            "source": "USPTO PPUBS",
            "query": brs_q,
            "ok": False,
            "error": err or "Failed to initialize USPTO PPUBS session",
            "total": 0,
            "items": [],
        }

    res = _execute_ppubs_query(brs_q, patent_type=patent_type, limit=limit, token=token, case_id=case_id)
    # If title-only search yields 0 for multi-word product query, auto-fallback to full-text AND recall
    if res.get("ok") and res.get("total", 0) == 0 and query and len(query.split()) >= 2 and not assignee:
        broad_q = build_ppubs_query(
            query=query, patent_type=patent_type, assignee=assignee, after_year=after_year, broad=True
        )
        if broad_q != brs_q:
            broad_res = _execute_ppubs_query(
                broad_q, patent_type=patent_type, limit=limit, token=token, case_id=case_id
            )
            if broad_res.get("ok") and broad_res.get("total", 0) > 0:
                broad_res["match_mode"] = "broad"
                return broad_res
    return res


def search_patents(
    query: str = "",
    country: str = "US",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
    limit: int = 10,
    prefer_ppubs: bool = False,
) -> Dict[str, Any]:
    """Use Google Patents first (or USPTO PPUBS directly when prefer_ppubs=True on US) with automatic fallback."""
    if prefer_ppubs and country.upper() == "US":
        ppubs = search_uspto_ppubs(
            query=query,
            patent_type=patent_type,
            assignee=assignee,
            after_year=after_year,
            limit=limit,
        )
        if ppubs.get("ok"):
            return ppubs
        gp = search_google_patents(
            query=query,
            country=country,
            patent_type=patent_type,
            assignee=assignee,
            after_year=after_year,
            limit=limit,
        )
        if gp.get("ok"):
            return gp
        ppubs["error"] = f"USPTO PPUBS: {ppubs.get('error')}; Google Patents: {gp.get('error')}"
        return ppubs

    gp = search_google_patents(
        query=query,
        country=country,
        patent_type=patent_type,
        assignee=assignee,
        after_year=after_year,
        limit=limit,
    )
    if gp.get("ok"):
        return gp
    if country.upper() in ("US", "ALL"):
        ppubs = search_uspto_ppubs(
            query=query,
            patent_type=patent_type,
            assignee=assignee,
            after_year=after_year,
            limit=limit,
        )
        if ppubs.get("ok"):
            if country.upper() == "ALL":
                ppubs = dict(ppubs, partial=True, requested_country="ALL", covered_country="US",
                             error=f"仅覆盖美国，全球查询失败: {gp.get('error')}")
            return ppubs
        combined_err = f"Google Patents: {gp.get('error')}; USPTO PPUBS: {ppubs.get('error')}"
        gp["error"] = combined_err
    return gp


def merge_patent_results(results: List[Dict[str, Any]], limit: int = 10) -> Dict[str, Any]:
    """Merge multiple patent query results (primary + synonym aliases) and deduplicate by publication_number."""
    if not results:
        return {"source": "Patent DB", "query": "", "ok": False, "error": "No queries", "total": 0, "items": []}
    ok_any = any(r.get("ok") for r in results)
    sources = sorted({str(r.get("source") or "") for r in results if r.get("ok") and r.get("source")})
    queries = [str(r.get("query") or "") for r in results if r.get("query")]
    errors = [f"{r.get('query', '')}: {r.get('error') or 'unverified'}" for r in results
              if not r.get("ok") or r.get("partial")]

    seen = set()
    merged_items: List[Dict[str, Any]] = []
    total_sum = 0
    broad_hits = 0
    exact_hits = 0
    for r in results:
        if r.get("ok"):
            r_tot = int(r.get("total") or 0)
            total_sum += r_tot
            if r_tot > 0:
                if r.get("match_mode") == "broad":
                    broad_hits += 1
                else:
                    exact_hits += 1
        for it in r.get("items") or []:
            key = (it.get("publication_number") or it.get("title") or "").upper()
            if not key or key in seen:
                continue
            seen.add(key)
            merged_items.append(it)

    out: Dict[str, Any] = {
        "source": " + ".join(sources) if sources else str(results[0].get("source") or "Patent DB"),
        "query": " | ".join(queries),
        "ok": ok_any,
        "partial": bool(errors), "errors": errors,
        "error": "; ".join(errors) or None,
        "total": len(merged_items), "query_total_sum": total_sum,
        "items": merged_items[:limit],
    }
    if broad_hits > 0 and exact_hits == 0:
        out["match_mode"] = "broad"
    return out


def search_patents_multi(
    queries: List[str],
    country: str = "US",
    patent_type: str = "DESIGN",
    after_year: Optional[int] = None,
    limit: int = 10,
    prefer_ppubs: bool = False,
) -> Dict[str, Any]:
    clean_queries: List[str] = []
    for q in queries:
        q = q.strip()
        if q and q not in clean_queries:
            clean_queries.append(q)
    if len(clean_queries) <= 1:
        return search_patents(
            query=clean_queries[0] if clean_queries else "",
            country=country,
            patent_type=patent_type,
            after_year=after_year,
            limit=limit,
            prefer_ppubs=prefer_ppubs,
        )
    per_limit = max(3, min(limit, 8))
    results: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(4, len(clean_queries))) as ex:
        futs = [
            ex.submit(
                search_patents,
                query=q,
                country=country,
                patent_type=patent_type,
                after_year=after_year,
                limit=per_limit,
                prefer_ppubs=prefer_ppubs,
            )
            for q in clean_queries
        ]
        for f in as_completed(futs):
            results.append(f.result())
    return merge_patent_results(results, limit=limit)


def _copyright_class_rank(reg_class: str) -> int:
    cls = (reg_class or "").upper()
    if cls.startswith("VA"):
        return 0
    if cls.startswith("PA"):
        return 1
    if cls.startswith("TX"):
        return 2
    if cls.startswith("SR"):
        return 3
    return 4


def clean_and_rank_copyright_items(
    raw_items: List[Dict[str, Any]], query: str, limit: int = 8
) -> Tuple[List[Dict[str, Any]], int]:
    """Filter blank legacy stubs, flag partial multi-word matches, and prioritize relevant VA/PA records."""
    q_tokens = [w.lower() for w in re.findall(r"[A-Za-z0-9]{2,}", query or "")]
    cleaned: List[Dict[str, Any]] = []
    skipped_blank = 0
    seen_regs = set()

    for it in raw_items:
        reg_num = str(it.get("registration_number") or "").strip()
        title_str = str(it.get("title") or "").strip()
        claimants = [c for c in (it.get("claimants") or []) if str(c).strip()]
        if not title_str and not claimants:
            skipped_blank += 1
            continue
        reg_key = reg_num.upper()
        if reg_key and reg_key in seen_regs:
            continue
        if reg_key:
            seen_regs.add(reg_key)

        haystack = f"{title_str} {' '.join(claimants)}".lower()
        matched = sum(1 for tok in q_tokens if tok in haystack) if q_tokens else 0
        all_matched = bool(q_tokens and matched == len(q_tokens))
        partial_match = bool(len(q_tokens) >= 2 and not all_matched)

        enriched = dict(it)
        enriched["partial_match"] = partial_match
        enriched["_matched_tokens"] = matched
        cleaned.append(enriched)

    # Sort: full-query match first -> more matched tokens -> VA/PA priority -> newest date first
    cleaned.sort(
        key=lambda x: (
            x.get("partial_match", False),
            -int(x.get("_matched_tokens", 0)),
            _copyright_class_rank(str(x.get("class") or "")),
            -(int(re.sub(r"\D", "", str(x.get("date") or "0")[:10]) or 0)),
        )
    )
    out_items: List[Dict[str, Any]] = []
    for x in cleaned[:limit]:
        x.pop("_matched_tokens", None)
        out_items.append(x)
    return out_items, skipped_blank


@_validated_response("US Copyright Office")
def search_us_copyright(query: str, limit: int = 8) -> Dict[str, Any]:
    q_enc = urllib.parse.quote(query.strip())
    fetch_size = max(12, min(limit * 3, 25))
    url = (
        f"{US_COPYRIGHT_API}?page_number=1&query={q_enc}"
        f"&records_per_page={fetch_size}"
    )
    status, raw, err = http_request(url, headers={"Accept": "application/json"})
    if err or status != 200:
        return {
            "source": "US Copyright Office",
            "query": query,
            "ok": False,
            "error": err or f"HTTP {status}",
            "total": 0,
            "filtered_blank": 0,
            "items": [],
        }
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {
            "source": "US Copyright Office",
            "query": query,
            "ok": False,
            "error": f"Invalid JSON: {exc}",
            "total": 0,
            "filtered_blank": 0,
            "items": [],
        }

    meta = _section(data, "metadata")
    total = _count(meta, "hit_count")
    raw_items: List[Dict[str, Any]] = []
    for entry in _records(data, "data", total):
        hit = entry["hit"]
        if not hit:
            raise ValueError("empty copyright record")
        reg_num = str(
            hit.get("copyright_number_for_display")
            or hit.get("registration_number")
            or ""
        )
        titles = hit.get("title_concatenated") or hit.get("titles") or []
        if isinstance(titles, list):
            title_str = "; ".join(
                t.get("title_proper", str(t)) if isinstance(t, dict) else str(t)
                for t in titles[:2]
            )
        else:
            title_str = str(titles)
        title_str = re.sub(r"\s+", " ", title_str).strip()
        claimants = hit.get("claimants_list") or []
        claimant_names: List[str] = []
        for c in claimants[:3]:
            if isinstance(c, dict):
                name = (
                    c.get("claimant_full_name")
                    or c.get("claimant_organization_name")
                    or c.get("claimant_name")
                    or ""
                )
                if name:
                    claimant_names.append(str(name).strip().rstrip(","))
            elif c:
                claimant_names.append(str(c).strip().rstrip(","))
        reg_class = hit.get("registration_class") or ""
        if isinstance(reg_class, list):
            reg_class = ",".join(str(x) for x in reg_class)
        if not reg_class and len(reg_num) >= 2 and reg_num[:2].isalpha():
            reg_class = reg_num[:2].upper()
        raw_items.append(
            {
                "registration_number": reg_num,
                "class": str(reg_class),
                "title": title_str[:180],
                "claimants": claimant_names,
                "date": str(hit.get("registration_date") or hit.get("latest_transaction_date_and_time") or "")[:10],
                "record_url": f"https://publicrecords.copyright.gov/detailed-record/{urllib.parse.quote(reg_num)}"
                if reg_num
                else "",
            }
        )

    ranked, skipped_blank = clean_and_rank_copyright_items(raw_items, query=query, limit=len(raw_items))
    items = ranked[:limit]
    partial = len(raw_items) != total or bool(skipped_blank) or len(items) < len(ranked)
    return {
        "source": "US Copyright Office",
        "query": query,
        "ok": True,
        "error": None,
        "total": total,
        "partial": partial,
        "retrieved": len(raw_items),
        "readable_unique": len(ranked),
        "filtered_blank": skipped_blank,
        "items": items,
    }


def search_us_copyright_multi(queries: List[str], limit: int = 10) -> Dict[str, Any]:
    """Query multiple suspected IP terms against US Copyright Office concurrently and merge."""
    clean_queries: List[str] = []
    for q in queries:
        q = q.strip()
        if q and q.lower() not in {x.lower() for x in clean_queries}:
            clean_queries.append(q)
    if not clean_queries:
        return {
            "source": "US Copyright Office",
            "query": "",
            "ok": True,
            "error": None,
            "total": 0,
            "filtered_blank": 0,
            "items": [],
        }
    if len(clean_queries) == 1:
        return search_us_copyright(clean_queries[0], limit=limit)

    per_limit = max(4, min(limit, 8))
    results: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(4, len(clean_queries))) as ex:
        futs = [ex.submit(search_us_copyright, q, per_limit) for q in clean_queries]
        for f in as_completed(futs):
            results.append(f.result())

    ok_any = any(r.get("ok") for r in results)
    errors = [f"{r.get('query', '')}: {r.get('error') or 'unverified'}" for r in results
              if not r.get("ok") or r.get("partial")]
    seen = set()
    merged_items: List[Dict[str, Any]] = []
    total_sum = 0
    filtered_sum = 0
    for r in results:
        if r.get("ok"):
            total_sum += int(r.get("total") or 0)
            filtered_sum += int(r.get("filtered_blank") or 0)
        for it in r.get("items") or []:
            key = str(it.get("registration_number") or it.get("title") or "").upper()
            if not key or key in seen:
                continue
            seen.add(key)
            item_copy = dict(it)
            item_copy["matched_query"] = r.get("query") or ""
            merged_items.append(item_copy)

    merged_items.sort(
        key=lambda x: (
            x.get("partial_match", False),
            _copyright_class_rank(str(x.get("class") or "")),
            -(int(re.sub(r"\D", "", str(x.get("date") or "0")[:10]) or 0)),
        )
    )
    return {
        "source": "US Copyright Office",
        "query": " | ".join(clean_queries),
        "ok": ok_any,
        "partial": bool(errors) or len(merged_items) > limit, "errors": errors,
        "error": "; ".join(errors) or None,
        "total": total_sum,
        "filtered_blank": filtered_sum,
        "items": merged_items[:limit],
    }


def build_verification_links(
    product: str,
    brand: Optional[str] = None,
    country: str = "US",
    suspected_ip: Optional[List[str]] = None,
) -> Dict[str, str]:
    q_prod = urllib.parse.quote(product.strip())
    q_brand = urllib.parse.quote((brand or product).strip())
    ip_primary = next((s.strip() for s in (suspected_ip or []) if s and s.strip()), "")
    tro_target = ip_primary or brand or product
    q_tro = urllib.parse.quote(tro_target.strip())
    gp_design_qs = build_google_patents_query(
        query=product, country=country, patent_type="DESIGN", limit=20
    )
    gp_utility_qs = build_google_patents_query(
        query=product, country=country, patent_type="PATENT", limit=20
    )
    links = {
        "google_patents_design": f"https://patents.google.com/?{gp_design_qs}",
        "google_patents_utility": f"https://patents.google.com/?{gp_utility_qs}",
        "uspto_patent_public_search": "https://ppubs.uspto.gov/pubwebapp/",
        "uspto_trademark_search": "https://tmsearch.uspto.gov/",
        "cnipa_patent_search": "https://pss-system.cponline.cnipa.gov.cn/",
        "baiten_search": "https://www.baiten.cn/",
        "wipo_design_db": "https://designdb.wipo.int/designdb/en/index.jsp",
        "wipo_brand_db": f"https://branddb.wipo.int/en/quicksearch?by=brandName&v={q_brand}",
        "euipo_esearch_image": "https://euipo.europa.eu/eSearch/",
        "euipo_tmview": "https://www.tmdn.org/tmview/",
        "us_copyright_portal": f"https://publicrecords.copyright.gov/search?query={q_prod}",
        "google_lens": "https://lens.google.com/",

        "justia_dockets": f"https://dockets.justia.com/search?query={urllib.parse.quote(tro_target.strip() + ' Schedule A')}",
        "sellerdefense_search": f"https://sellerdefense.cn/?s={q_tro}",
    }
    host = {"US": "com", "DE": "de", "GB": "co.uk", "UK": "co.uk", "JP": "co.jp",
            "FR": "fr", "CA": "ca", "IT": "it", "ES": "es"}.get(country.upper())
    if host:
        links["amazon_search"] = f"https://www.amazon.{host}/s?k={q_prod}"
        if host == "com":
            links["amazon_us_search"] = links["amazon_search"]
    if ip_primary:
        links["us_copyright_ip_portal"] = (
            f"https://publicrecords.copyright.gov/search?query={urllib.parse.quote(ip_primary)}"
        )
    return links


def detect_visual_ip_category(product: str, listing: str = "") -> List[str]:
    """Detect high-signal figurative/decorative carrier keywords prone to hidden character IP."""
    combined = f"{product or ''} {listing or ''}".lower()
    hits: List[str] = []
    seen = set()
    for tok in re.findall(r"[a-z]+", combined):
        if tok in VISUAL_IP_CATEGORY_KEYWORDS and tok not in seen:
            seen.add(tok)
            hits.append(tok)
    return hits


def evaluate_marketplace_signals(
    listing_age_months: Optional[float] = None,
    fba_sellers: Optional[int] = None,
    zombie_suspected: bool = False,
    shared_images: bool = False,
    ip_resemblance: bool = False,
    visual_ip_category_hits: Optional[List[str]] = None,
    visual_checked: bool = False,
) -> Optional[Dict[str, Any]]:
    """Cross-evaluate Amazon listing age, FBA seller structure, shared images, and suspected IP resemblance."""
    if (
        listing_age_months is None
        and fba_sellers is None
        and not zombie_suspected
        and not shared_images
        and not ip_resemblance
        and not (visual_ip_category_hits and not visual_checked)
    ):
        return None

    notes: List[str] = []
    if ip_resemblance:
        if shared_images:
            notes.append("检测到多店共用公模/社媒同款主图，叠加 IP 侵权与图片版权双重地雷。")
        if zombie_suspected:
            notes.append("同时存在老链接翻新/合并僵尸迹象，上架时长不可信。")
        age_txt = f"上架约 {listing_age_months:.0f} 个月" if listing_age_months is not None else "近期在售"
        seller_txt = f"、已有约 {fba_sellers} 家不同链接在售" if fba_sellers is not None else ""
        if listing_age_months is not None and listing_age_months < 12:
            level = "极高风险（疑似去敏蹭热映/知名 IP 窗口期）"
            summary = f"外观高度疑似知名影视/动漫/游戏角色衍生款，且{age_txt}{seller_txt}；多家白牌跟卖并不代表安全，属于典型的“文案去词躲机审、尚未集中收网”阶段。"
        else:
            level = "极高风险（疑似角色/大厂 IP 衍生侵权）"
            summary = f"外观高度疑似受版权保护的知名角色/IP 衍生品（{age_txt}{seller_txt}）；多家卖家跟卖不能构成版权现有设计抗辩。"
        return {
            "level": level,
            "summary": summary,
            "action": "不建议直接跟卖同款；若要做同类玩法/品类，必须彻底去除角色标志性特征（轮廓、五官、标志道具/配色），做原创通用动物或造型并全部实拍。",
            "notes": [
                "禁止把“卖的人挺多 / 没搜到专属 TRO 案号”当安全背书，大厂 IP 维权常以批量图搜投诉或 Schedule A 密封 TRO 突袭收网。"
            ] + notes,
        }

    if zombie_suspected:
        if shared_images:
            notes.append("检测到多店共用同款主图，严禁直接搬运公模套图，防止触发图片版权投诉。")
        return {
            "level": "时间信号失效（需核验真实首评）",
            "summary": "检测到疑似老链接换款/合并僵尸，详情页 Date First Available 不可信。",
            "action": "请以该款产品最早出现对应图片评论的日期为准，再重新评估是否存在审查盲区。",
            "notes": ["老链接翻新/合并僵尸会人为拉长上架时间，不能作为现有设计抗辩依据。"] + notes,
        }

    age = listing_age_months
    sellers = fba_sellers

    if age is not None and age >= 24:
        if sellers is not None and sellers <= 2:
            level = "极高风险（长期垄断护城河）"
            summary = f"同款已上架约 {age:.0f} 个月，但仅有 {sellers} 家 FBA 稳定在售，大概率存在专利或强品牌壁垒。"
            action = "切勿盲目跟进；优先用 --assignee 反查这 1~2 家头部品牌/公司主体名下的外观与发明专利。"
            notes.append("老链接长期垄断通常意味着竞品进不去或已被投诉清场。")
        elif sellers is not None and sellers >= 5:
            level = "较低风险（公模/通货特征）"
            summary = f"同款已上架约 {age:.0f} 个月且有 {sellers} 家不同品牌 FBA 稳定在售，公模概率高。"
            action = "仍需排查 TRO“养肥再杀”预警、20 年期发明专利以及欧盟不实审抢注风险。"
            notes.append("长期多店公开发售可作为潜在现有设计（Prior Art）抗辩线索，但不能免疫发明专利与 TRO。")
        else:
            level = "中等风险（需结合卖家结构复核）"
            summary = f"同款已上架约 {age:.0f} 个月" + (f"（当前同款 FBA 约 {sellers} 家）" if sellers is not None else "（未提供同款 FBA 卖家数）") + "。"
            action = "核对同款 FBA 卖家数量与最早图评日期，并重点排查 TRO 预警与发明专利。"
    elif age is not None and age < 12:
        if (sellers is not None and sellers >= 4) or shared_images:
            level = "中低风险（新起量公模 · 警惕审查盲区）"
            seller_desc = f"且已有 {sellers} 家不同链接在售同款" if sellers is not None else "且存在多店共用公模图"
            summary = f"同款上架约 {age:.0f} 个月{seller_desc}，倾向近期起量的工厂现货公模，但仍处于专利审查盲区期（Pending）。"
            action = "可先向工厂核实是否为公开公模/无客户买断专利后小批试水；严禁搬运公模图，长期主力款建议微改轮廓。"
            notes.append("美国/欧洲专利从申请到公开常有数月至 18 个月空窗期，近期起量公模不排除有人刚递交抢注。")
        elif sellers is not None and sellers <= 2:
            level = "高风险（新上架低竞争 · 疑似私模审查盲区）"
            summary = f"同款上架仅约 {age:.0f} 个月且仅有 {sellers} 家在售，高度疑似私模或正处于专利申请未公开的审查盲区（Pending）。"
            action = "官方库查不到不代表无专利；切勿直接照搬，建议对核心轮廓/结构做明显差异化改款后再推。"
            notes.append("美国/欧洲专利从申请到公开常有数月至 18 个月空窗期。")
        else:
            level = "高风险（专利审查盲区期）"
            summary = f"同款上架仅约 {age:.0f} 个月，若造型新颖或结构独特，极易处于专利申请未公开的审查盲区（Pending）。"
            action = "官方库查不到不代表无专利；建议对核心轮廓/结构做明显差异化改款后再推，并定期复查。"
            notes.append("美国/欧洲专利从申请到公开常有数月至 18 个月空窗期。")
    else:
        level = "中等风险（持续观察）"
        summary = (
            (f"同款上架约 {age:.0f} 个月" if age is not None else "未提供上架时长")
            + (f"，同款 FBA 约 {sellers} 家。" if sellers is not None else "。")
        )
        action = "结合头部竞品持有人专利反查与商标词排雷结果综合决策。"

    if shared_images:
        notes.append("检测到多店共用相同主图（典型工厂公模套图），切勿直接复用竞品/工厂主图，防止触发图片版权投诉。")

    # Lightweight non-blocking guardrail: prevent silent downgrade to low/medium-low public mold
    # on high visual-IP carrier categories until main image is checked.
    cat_hits = [h for h in (visual_ip_category_hits or []) if h]
    if (
        cat_hits
        and not visual_checked
        and (level.startswith("中低风险") or level.startswith("较低风险"))
    ):
        hit_str = ", ".join(cat_hits[:4])
        level = "中等风险（造型/图案类公模 · 须看主图排除隐藏 IP 后再降级）"
        action = (
            "请先查看商品主图确认无影视/动漫/游戏角色擦边（确认无隐藏 IP 后可传 --visual-checked 按公模评估）；"
            + action
        )
        notes.append(
            f"检测到高视觉 IP 风险载体词（{hit_str}），未完成主图视觉复核前暂不降级为中低/较低风险公模。"
        )

    return {
        "level": level,
        "summary": summary,
        "action": action,
        "notes": notes,
    }


def _incomplete(result):
    return not result.get("ok") or result.get("partial") or result.get("exact_match_count_is_sample") and not result.get("exact_match_count")


def coverage_gaps(scan):
    meta = scan.get("meta", {})
    gaps = []
    if meta.get("product") and not scan.get("trademarks") and not scan.get("suspected_ip_trademarks"):
        gaps.append("未检索商标候选词")
    if str(meta.get("country") or "US").upper() != "US":
        gaps.append("美国检索不覆盖全部目标地区的商标与版权")
    if meta.get("omitted_terms"):
        gaps.append("未查候选词 " + "、".join(meta["omitted_terms"]))
    if "时间信号失效" in (scan.get("marketplace_signal") or {}).get("level", ""):
        gaps.append("时间信号失效")
    if meta.get("visual_pending"):
        gaps.append("待核主图")
    for key in ("design_patents", "utility_patents", "assignee_patents", "copyrights",
                "owner_trademarks", "suspected_ip_copyrights", "trademarks", "suspected_ip_trademarks"):
        value = scan.get(key)
        for record in value if isinstance(value, list) else [value]:
            if record is not None and _incomplete(record):
                gaps.append(f"{key} {record.get('term', '')} {record.get('error') or '抽样未核全'}")
    return gaps


def compute_overall_risk(scan_result: Dict[str, Any]) -> Tuple[str, int, str]:
    """Compute a deterministic risk tier (HIGH/MEDIUM/LOW) and brief rationale for batch ranking."""
    reasons: List[str] = []
    score = 1

    mkt = scan_result.get("marketplace_signal")
    if mkt:
        lvl = mkt.get("level", "")
        if "极高风险" in lvl or "高风险" in lvl:
            score = max(score, 3)
            reasons.append(lvl)
        elif "中低风险" in lvl or "中等风险" in lvl:
            score = max(score, 2)
            reasons.append(lvl)

    dp = scan_result.get("design_patents") or {}
    if dp.get("ok") and dp.get("total", 0) >= 20:
        score = max(score, 3)
        reasons.append(f"外观专利密集({dp['total']})")
    elif dp.get("ok") and dp.get("total", 0) > 0:
        score = max(score, 2)
        reasons.append(f"外观命中({dp['total']})")

    tm_hits: List[str] = []
    for t in (scan_result.get("trademarks") or []):
        if not (t.get("ok") and t.get("total", 0) > 0):
            continue
        # Only escalate on exact standalone wordmarks, explicit brand/keyword checks, or single-class hits
        if t.get("exact_match_count", 0) > 0 or t.get("is_explicit") or t.get("total", 0) <= 15:
            tm_hits.append(f"{t.get('term')}({t.get('exact_match_count') or t.get('total')})")
    if tm_hits:
        score = max(score, 2)
        reasons.append("Live商标:" + ",".join(tm_hits[:2]))

    cr = scan_result.get("copyrights") or {}
    va_count = sum(
        1
        for it in (cr.get("items") or [])
        if str(it.get("class") or "").startswith("VA") and not it.get("partial_match")
    )
    if va_count > 0:
        score = max(score, 2)
        reasons.append(f"VA视觉版权({va_count}+)")

    ip_cr = scan_result.get("suspected_ip_copyrights") or {}
    ip_visual_count = sum(
        1
        for it in (ip_cr.get("items") or [])
        if str(it.get("class") or "").startswith(("VA", "PA"))
    )
    if ip_visual_count > 0:
        score = max(score, 3)
        reasons.append(f"疑似IP版权({ip_cr.get('total') or ip_visual_count})")

    ip_tm_hits: List[str] = []
    for t in (scan_result.get("suspected_ip_trademarks") or []):
        if t.get("ok") and (t.get("exact_match_count", 0) > 0 or t.get("total", 0) > 0):
            ip_tm_hits.append(f"{t.get('term')}({t.get('exact_match_count') or t.get('total')})")
    if ip_tm_hits:
        score = max(score, 3)
        reasons.append("疑似IP商标:" + ",".join(ip_tm_hits[:2]))

    for key, label in [("utility_patents", "发明专利"), ("assignee_patents", "持有人专利"), ("owner_trademarks", "持有人商标")]:
        evidence = scan_result.get(key) or {}
        if evidence.get("ok") and evidence.get("total"):
            score = max(2, score)
            reasons.append(f"{label}命中 {evidence['total']}，需人工核对")
    gaps = coverage_gaps(scan_result)
    if gaps:
        reasons.append("部分未核实 " + "、".join(gaps))
        if score == 1:
            return "UNVERIFIED", 2, "；".join(reasons)
    tier = {3: "HIGH", 2: "MEDIUM", 1: "LOW"}[score]
    return tier, score, "；".join(reasons) if reasons else "未检出明显公开冲突（仍须人工图搜）"


def is_design_patent(item: Dict[str, Any]) -> bool:
    number = normalize_patent_number(item.get("publication_number") or "")
    return bool(re.fullmatch(r"USD\d+S1?|CN\d+S", number))


def enrich_mixed_patent_images(result: Dict[str, Any], preview_images: int) -> None:
    """Keep utility grants out of the image budget for mixed searches."""
    if preview_images and result and result.get("ok"):
        designs = [item for item in result.get("items") or [] if is_design_patent(item)]
        if designs:
            enrich_patent_images({"ok": True, "items": designs}, max_previews=preview_images)


def format_patents_markdown(
    pat_res: Dict[str, Any],
    heading: str,
    as_table: bool = True,
    empty_note: str = "",
    preview_images: int = 0,
) -> List[str]:
    lines: List[str] = []
    broad_tag = " · 全文宽召回兜底" if pat_res.get("match_mode") == "broad" else ""
    lines.append(
        f"### {heading}（{pat_res.get('source', 'Patent DB')}{broad_tag} · 命中 {pat_res.get('total', 0)} 条，展示前 {len(pat_res.get('items', []))} 条）"
    )
    if "query_total_sum" in pat_res:
        lines.append(f"- 查询命中量合计 {pat_res['query_total_sum']}（含重复），已取唯一文献 {pat_res['total']}。")
    if pat_res.get("partial"):
        lines.append(f"- 部分覆盖，{pat_res.get('error')}")
    if not pat_res.get("ok"):
        lines.append(f"- ⚠️ 查询异常：{pat_res.get('error')}")
    elif not pat_res.get("items"):
        lines.append(
            f"- {empty_note or '未检出直接匹配的公开专利（注意：造型/动物/工艺品类外观专利标题常仅写抽象品名，文本 0 命中不等于无专利，仍须结合图搜与审查盲区复核）。'}"
        )
    elif as_table:
        show_img_col = preview_images != 0 and any(
            is_design_patent(it) or it.get("thumbnail_url") or it.get("image_url")
            for it in pat_res["items"]
        )
        if show_img_col:
            lines.append("| 专利号 | 外观图（点图放大） | 标题 | 持有人 | 申请日 / 授权或公开日 | 链接 |")
            lines.append("| :--- | :---: | :--- | :--- | :--- | :--- |")
        else:
            lines.append("| 专利号 | 标题 | 持有人 | 申请日 / 授权或公开日 | 链接 |")
            lines.append("| :--- | :--- | :--- | :--- | :--- |")
        shown_previews = 0
        for it in pat_res["items"]:
            dates = f"{it.get('filing_date', '')} / {it.get('grant_date') or it.get('publication_date', '')}"
            link_parts = []
            if it.get("patent_url"):
                link_parts.append(f"[详情]({it['patent_url']})")
            full_link = it.get("image_url") or it.get("thumbnail_url")
            if full_link:
                link_parts.append(f"[大图]({full_link})")
            if it.get("pdf_url"):
                link_parts.append(f"[PDF]({it['pdf_url']})")
            pub = it.get("publication_number", "")
            title = str(it.get("title") or "")[:50].replace("|", r"\|")
            asg = str(it.get("assignee") or "待核实").replace("|", r"\|")
            if show_img_col:
                thumb_u = it.get("thumbnail_url") or it.get("image_url") or ""
                pdf = uspto_public_pdf_url(pub) or it.get("pdf_url")
                zoom_u = it.get("image_url") or pdf or it.get("patent_url") or thumb_u
                allow_more = preview_images < 0 or shown_previews < preview_images
                if thumb_u and allow_more:
                    img_cell = f"[![{pub}]({thumb_u})]({zoom_u})"
                    if pdf and pdf != it.get("pdf_url"):
                        link_parts.append(f"[官方PDF看图]({pdf})")
                    shown_previews += 1
                elif is_design_patent(it) or thumb_u:
                    img_cell = f"[官方PDF看图]({pdf})" if pdf else "待核图"
                elif it.get("pdf_url"):
                    img_cell = f"[PDF]({it['pdf_url']})"
                else:
                    img_cell = "-"
                lines.append(
                    f"| `{pub}` | {img_cell} | {title} | {asg} | {dates} | {' / '.join(link_parts)} |"
                )
            else:
                lines.append(
                    f"| `{pub}` | {title} | {asg} | {dates} | {' / '.join(link_parts)} |"
                )
    else:
        shown_previews = 0
        for it in pat_res["items"]:
            extra_links = ""
            full_link = it.get("image_url") or it.get("thumbnail_url")
            if full_link:
                extra_links += f" / [大图]({full_link})"
            if it.get("pdf_url"):
                extra_links += f" / [PDF]({it['pdf_url']})"
            pub = it.get("publication_number", "")
            lines.append(
                f"- `{pub}` **{it.get('title', '')}**（{it.get('assignee') or '未知持有人'}，申请日 {it.get('filing_date', '')}）[详情]({it.get('patent_url', '')})"
                + extra_links
            )
            thumb_u = it.get("thumbnail_url") or it.get("image_url") or ""
            zoom_u = it.get("image_url") or it.get("patent_url") or thumb_u
            allow_more = preview_images < 0 or shown_previews < preview_images
            if preview_images != 0 and thumb_u and allow_more:
                lines.append(f"  [![{pub}]({thumb_u})]({zoom_u})")
                shown_previews += 1
    has_cn_design_without_img = any(
        re.match(r"^CN\d+S$", str(it.get("publication_number") or "").upper())
        and not (it.get("thumbnail_url") or it.get("image_url"))
        for it in (pat_res.get("items") or [])
    )
    if has_cn_design_without_img:
        lines.append(
            "- ℹ️ **中国外观专利看图提示**：Google Patents 对中国外观专利（`CN...S`）常不显示图纸，查看高清六视图请用 [国知局专利检索系统](https://pss-system.cponline.cnipa.gov.cn/) 或 [佰腾网](https://www.baiten.cn/) 搜索上述专利号。"
        )
    lines.append("")
    return lines


def format_trademarks_markdown(
    tm_list: List[Dict[str, Any]],
    owner_tms: Optional[Dict[str, Any]] = None,
    nice_class: Optional[str] = None,
    heading: str = "4. 美国商标实时核查（USPTO Trademark Search · 仅有效 Live）",
    detail_items: bool = False,
) -> List[str]:
    lines: List[str] = []
    if not tm_list and not owner_tms:
        return lines
    ic_note = f" · 分类 IC {nice_class}" if nice_class else ""
    if heading.endswith("）") and ic_note:
        heading_line = heading[:-1] + ic_note + "）"
    else:
        heading_line = heading + ic_note
    lines.append(f"### {heading_line}")
    if tm_list:
        any_dead_scope = any(
            (not it.get("alive", True))
            for tm in tm_list
            for it in (tm.get("items") or [])
        )
        count_col = "命中数（精确词标）" if any_dead_scope else "Live 命中数（精确词标）"
        lines.append(f"| 检索词 | {count_col} | 代表性商标 / 尼斯分类 / 持有人 |" if any_dead_scope else f"| 检索词 | {count_col} | 代表性有效商标 / 尼斯分类 / 持有人 |")
        lines.append("| :--- | :---: | :--- |")
        for tm in tm_list:
            term = tm.get("term", "")
            if not tm.get("ok"):
                lines.append(f"| `{term}` | - | ⚠️ 查询异常：{tm.get('error')} |")
                continue
            total = tm.get("total", 0)
            exact_cnt = tm.get("exact_match_count", 0)
            is_sample = bool(tm.get("exact_match_count_is_sample"))
            items = tm.get("items") or []
            dead_items = tm.get("dead_items") or []
            if not items:
                if is_sample:
                    lines.append(f"| `{term}` | {total} | 已抽查 {tm.get('fetched_count', 0)}，样本内未检出精确词标，剩余未核实 |")
                    continue
                if dead_items:
                    d0 = dead_items[0]
                    d_cls = ",".join(d0.get("classes") or []) or "-"
                    d_own = ", ".join(d0.get("owners") or [])[:36] or "-"
                    d_sn = d0.get("serial_number", "")
                    d_tsdr = f"[TSDR]({d0['tsdr_url']})" if d0.get("tsdr_url") else ""
                    lines.append(
                        f"| `{term}` | 0 | 无 Live；发现历史 Dead：`{d0.get('wordmark') or term}`（Class {d_cls} · {d_own} · SN {d_sn} {d_tsdr}） |"
                    )
                else:
                    lines.append(f"| `{term}` | 0 | 未检出精准匹配的 Live 商标 |")
            else:
                top = items[0]
                cls = ",".join(top.get("classes") or []) or "-"
                own = ", ".join(top.get("owners") or []) or "待核实"
                status = top.get("status") or "状态待核实"
                sn = top.get("serial_number", "")
                tsdr = f"[TSDR]({top['tsdr_url']})" if top.get("tsdr_url") else ""
                sample_suffix = "，抽样内" if is_sample else ""
                exact_label = (
                    f"**{total}**（精确 {exact_cnt}{sample_suffix}）"
                    if exact_cnt
                    else f"{total}（多为复合词{sample_suffix}）"
                )
                lines.append(
                    f"| `{term}` | {exact_label} | `{top.get('wordmark') or term}`（Class {cls} · {own} · {status} · SN {sn} {tsdr}） |"
                )
        if detail_items:
            for tm in tm_list:
                if not tm.get("ok"):
                    continue
                exact_pool = tm.get("exact_items") or []
                items = exact_pool if exact_pool else (tm.get("items") or [])
                if not items:
                    continue
                display_rows = items[:30]
                label = "全部精确词标明细" if any(it.get("exact_wordmark") for it in display_rows) and exact_pool else "匹配记录明细"
                sample_note = ""
                if tm.get("exact_match_count_is_sample"):
                    sample_note = f" · 仅抽样前 {tm.get('fetched_count', len(items))} 条"
                lines.append("")
                lines.append(f"**{label}（展示 {len(display_rows)} / {len(items)} 条{sample_note}）**")
                lines.append("")
                lines.append("| 词标 | 尼斯分类 | 状态 / 关键日期 | 持有人 | 商品/服务范围 | 记录 |")
                lines.append("| :--- | :--- | :--- | :--- | :--- | :---: |")
                for it in display_rows:
                    wm = (it.get("wordmark") or "-").replace("|", "/")
                    cls = ", ".join(it.get("classes") or []) or "-"
                    st_lbl = _format_tm_status_short(it.get("status") or "", it.get("alive"))
                    dt_parts = []
                    if it.get("filed_date"):
                        dt_parts.append(f"申 {it['filed_date']}")
                    if it.get("registration_date"):
                        dt_parts.append(f"注 {it['registration_date']}")
                    st_cell = st_lbl + (f"<br>{' / '.join(dt_parts)}" if dt_parts else "")
                    own = (", ".join(it.get("owners") or []) or "待核实").replace("|", "/")
                    gs_all = it.get("goods_services_all") or []
                    if gs_all:
                        if nice_class:
                            ic_pat = re.compile(
                                rf"\bIC\s*0*{re.escape(nice_class.lstrip('0') or '0')}\b",
                                re.IGNORECASE,
                            )
                            ordered_gs = sorted(gs_all, key=lambda g: (0 if ic_pat.search(g) else 1))
                        else:
                            ordered_gs = list(gs_all)
                        per_entry = 110 if len(ordered_gs) > 1 else 180
                        gs_parts = []
                        for g in ordered_gs[:3]:
                            gc = re.sub(r"\s+", " ", g).replace("|", "/").strip()
                            if len(gc) > per_entry:
                                gc = gc[: per_entry - 3] + "..."
                            gs_parts.append(gc)
                        if len(ordered_gs) > 3:
                            gs_parts.append(f"（另 {len(ordered_gs) - 3} 类）")
                        gs_txt = " / ".join(gs_parts)
                    else:
                        gs_txt = re.sub(r"\s+", " ", it.get("goods_services") or "-").replace("|", "/")
                        if len(gs_txt) > 180:
                            gs_txt = gs_txt[:177] + "..."
                    sn = it.get("serial_number", "")
                    link = f"[SN {sn}]({it['tsdr_url']})" if it.get("tsdr_url") else f"SN {sn}"
                    lines.append(f"| `{wm}` | {cls} | {st_cell} | {own} | {gs_txt} | {link} |")
                if len(items) > len(display_rows):
                    lines.append(f"- ℹ️ 另有 {len(items) - len(display_rows)} 条记录未展开，可加 `--ic` / `--goods` 缩小范围或改用 `--format json`。")
    if owner_tms is not None and not owner_tms.get("ok"):
        lines.append(f"- 持有人商标反查失败，{owner_tms.get('error')}")
    elif owner_tms and not owner_tms.get("items"):
        lines.append("- 持有人商标反查无匹配记录。")
    if owner_tms and owner_tms.get("ok") and owner_tms.get("items"):
        lines.append("")
        lines.append(f"- **持有人/实体名下 Live 商标反查（命中 {owner_tms.get('total', 0)} 条）**：")
        for it in owner_tms["items"][:5]:
            cls = ",".join(it.get("classes") or []) or "-"
            own = ", ".join(it.get("owners") or [])[:36] or "-"
            tsdr = f"[TSDR]({it['tsdr_url']})" if it.get("tsdr_url") else ""
            lines.append(
                f"  - `{it.get('wordmark')}`（Class {cls} · {own} · 状态 {it.get('status') or 'LIVE'} · SN {it.get('serial_number')} {tsdr}）"
            )
    lines.append("")
    return lines


def format_copyrights_markdown(cr: Dict[str, Any], heading: str = "5. 美国版权局登记记录") -> List[str]:
    lines: List[str] = []
    filtered_note = f"，已过滤 {cr.get('filtered_blank', 0)} 条空壳旧记录" if cr.get("filtered_blank") else ""
    lines.append(
        f"### {heading}（命中 {cr.get('total', 0)} 条，展示前 {len(cr.get('items', []))} 条{filtered_note}）"
    )
    if not cr.get("ok"):
        lines.append(f"- ⚠️ 查询异常：{cr.get('error')}")
    elif cr.get("partial"):
        lines.append("- ⚠️ 版权记录未核全，不能视为零命中，请核对原始记录。")
    elif not cr.get("items"):
        lines.append("- 未检出直接匹配的版权登记记录。")
    if cr.get("ok") and cr.get("items"):
        all_partial = all(it.get("partial_match") for it in cr["items"])
        if all_partial:
            lines.append("- ℹ️ 下列记录仅部分命中单个通用词（低相关性），可能与目标造型无关：")
        for it in cr["items"]:
            clm = ", ".join(it.get("claimants") or []) or "未披露"
            partial_tag = " [部分词命中]" if it.get("partial_match") else ""
            q_tag = f"（词：`{it['matched_query']}`）" if it.get("matched_query") else ""
            lines.append(
                f"- `{it['registration_number']}`（{it['class'] or '登记'}）**{it['title'] or '无标题'}**{partial_tag}{q_tag} · 权利人：{clm} · {it['date']} [记录]({it['record_url']})"
            )
    lines.append("")
    return lines


def format_markdown_report(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    gaps = coverage_gaps(result)
    if gaps:
        lines.append("**部分未核实** " + "、".join(gaps))
    if result.get("meta", {}).get("omitted_terms"):
        lines.append("未检索自动候选词 " + "、".join(result["meta"]["omitted_terms"]))
    meta = result.get("meta") or {}
    elapsed = meta.get("elapsed_sec")
    elapsed_str = f" · 耗时 {elapsed:.1f}s" if isinstance(elapsed, (int, float)) else ""
    lines.append(
        f"## 零成本 IP 侵权初筛结果：`{meta.get('product', '')}`"
        + (f"（站点：{meta.get('country', 'US')}{elapsed_str}）" if meta.get("country") else "")
    )
    if meta.get("aliases"):
        lines.append(f"- **已扩展专利同义词**：`{'`, `'.join(meta['aliases'])}`")
    if meta.get("suspected_ip"):
        lines.append(f"- **已追加疑似关联 IP 核查**：`{'`, `'.join(meta['suspected_ip'])}`")
    if meta.get("nice_class"):
        lines.append(f"- **目标尼斯分类过滤**：`IC {meta['nice_class']}`")
    lines.append("")

    # 0. Marketplace auxiliary signals
    mkt = result.get("marketplace_signal")
    if mkt:
        lines.append(f"### 0. 亚马逊前台辅助信号初判：**{mkt['level']}**")
        lines.append(f"- **信号解读**：{mkt['summary']}")
        lines.append(f"- **建议动作**：{mkt['action']}")
        for n in mkt.get("notes") or []:
            lines.append(f"- **风险提示**：{n}")
        lines.append("")

    preview_images = int(meta.get("preview_images", -1) if meta.get("preview_images") is not None else -1)
    # 1. Design Patents
    dp = result.get("design_patents")
    if dp:
        lines.extend(
            format_patents_markdown(
                dp,
                heading="1. 外观设计专利",
                as_table=True,
                empty_note="未检出直接匹配的公开外观专利（注意：动物/玩偶/摆件等造型类外观专利标题常仅写 Coaster/Toy 等抽象词，文本 0 命中绝不等于无专利，请务必结合图搜与审查盲区复核）。",
                preview_images=preview_images,
            )
        )

    # 2. Competitor / Assignee reverse lookup
    ap = result.get("assignee_patents")
    if ap:
        lines.extend(
            format_patents_markdown(
                ap,
                heading="2. 竞品/持有人名下专利反查",
                as_table=True,
                preview_images=preview_images,
                empty_note="该持有人名下未检出匹配专利（建议换公司主体名/法定代表人拼音复查）。",
            )
        )

    # 3. Utility Patents
    up = result.get("utility_patents")
    if up:
        lines.extend(
            format_patents_markdown(
                up,
                heading="3. 发明/实用专利",
                as_table=False,
                empty_note="未检出直接匹配的公开实用/发明专利。",
            )
        )

    # 4. Trademarks
    tm_list = result.get("trademarks") or []
    owner_tms = result.get("owner_trademarks")
    if tm_list or owner_tms:
        lines.extend(
            format_trademarks_markdown(
                tm_list,
                owner_tms=owner_tms,
                nice_class=meta.get("nice_class"),
                heading="4. 美国商标实时核查（USPTO Trademark Search · 仅有效 Live）",
            )
        )

    # 5. Copyrights
    cr = result.get("copyrights")
    if cr:
        lines.extend(format_copyrights_markdown(cr, heading="5. 美国版权局登记记录（按产品词）"))

    # 5b. Suspected Hidden IP Check (Copyright + Cross-Class Trademark)
    ip_cr = result.get("suspected_ip_copyrights")
    ip_tms = result.get("suspected_ip_trademarks") or []
    if ip_cr:
        lines.extend(
            format_copyrights_markdown(ip_cr, heading="5b. 疑似关联 IP 版权登记核查（优先 VA/PA 视觉视听）")
        )
    if ip_tms:
        lines.extend(
            format_trademarks_markdown(
                ip_tms,
                nice_class=None,
                heading="5c. 疑似关联 IP 全类目商标核查（不受单一尼斯分类限制）",
            )
        )

    # 6. Direct Verification Links
    links = result.get("verification_links") or {}
    if links:
        lines.append("### 6. 人工深挖、以图搜图与 TRO 卷宗直达入口")
        cn_design_part = (
            f" · [国知局 CN 外观库]({links['cnipa_patent_search']}) · [佰腾网查 CN 图]({links['baiten_search']})"
            if str(meta.get("country") or "").upper() in ("CN", "ALL") and links.get("cnipa_patent_search")
            else ""
        )
        lines.append(
            f"- 外观图比对：[Google Patents 外观]({links['google_patents_design']}){cn_design_part} · "
            f"[WIPO 全球外观库]({links['wipo_design_db']}) · "
            f"[EUIPO 欧洲以图搜图]({links['euipo_esearch_image']}) · "
            f"[Google Lens]({links['google_lens']})"
        )
        cr_ip_part = (
            f" · [美国版权局(疑似IP)]({links['us_copyright_ip_portal']})"
            if links.get("us_copyright_ip_portal")
            else ""
        )
        lines.append(
            f"- 商标/版权复核：[USPTO 商标库]({links['uspto_trademark_search']}) · "
            f"[WIPO 全球商标]({links['wipo_brand_db']}) · "
            f"[欧盟 TMview]({links['euipo_tmview']}) · "
            f"[美国版权局]({links['us_copyright_portal']}){cr_ip_part}"
        )
        storefront = links.get("amazon_search") or links.get("amazon_us_search")
        tro_parts = [f"[亚马逊前台]({storefront})"] if storefront else []
        if links.get("justia_dockets"):
            tro_parts.append(f"[Justia 联邦卷宗/Schedule A]({links['justia_dockets']})")
        if links.get("sellerdefense_search"):
            tro_parts.append(f"[SellerDefense TRO库]({links['sellerdefense_search']})")
        lines.append(
            f"- 前台与 TRO 实锤核查：{' · '.join(tro_parts)} · "
            f"微信搜一搜关键词：`{meta.get('product', '')} 侵权` / `{meta.get('product', '')} 专利` / `{meta.get('product', '')} TRO`"
        )
        lines.append("")

    lines.append(
        "> ⚠️ **免责与盲区提示**：免费官方库存在**专利申请至公开的审查盲区期（数月至 18 个月）**，且无法覆盖尚未解封的美国联邦法院密封 TRO 案件（Sealed Docket）与付费以图搜全球外观专利引擎；本报告用于上架前初筛，高投入/开私模产品仍建议结合官方外观图比对或专业知产律师核验。"
    )
    return "\n".join(lines)


def run_single_scan(
    product: str,
    country: str = "US",
    brand: str = "",
    assignee: str = "",
    aliases: Optional[List[str]] = None,
    suspected_ip: Optional[List[str]] = None,
    keywords: str = "",
    listing: str = "",
    nice_class: Optional[str] = None,
    after_year: Optional[int] = None,
    listing_age_months: Optional[float] = None,
    fba_sellers: Optional[int] = None,
    zombie_suspected: bool = False,
    shared_images: bool = False,
    ip_resemblance: bool = False,
    visual_checked: bool = False,
    enforce_visual_guard: bool = True,
    prefer_ppubs: bool = False,
    limit: int = 8,
    max_tm_terms: int = 8,
    include_utility: bool = True,
    preview_images: int = -1,
) -> Dict[str, Any]:
    t0 = time.monotonic()
    alias_list = [a.strip() for a in (aliases or []) if a and a.strip()]
    suspected_ip_list: List[str] = []
    for ip_term in (suspected_ip or []):
        s = ip_term.strip()
        if s and s.lower() not in {x.lower() for x in suspected_ip_list}:
            suspected_ip_list.append(s)
    effective_ip_resemblance = bool(ip_resemblance or suspected_ip_list)

    design_queries = [product.strip()] + [a for a in alias_list if a.lower() != product.strip().lower()]
    ic_norm = normalize_nice_class(nice_class)

    tm_terms: List[str] = []
    explicit_terms = set()
    if brand:
        b = brand.strip()
        tm_terms.append(b)
        explicit_terms.add(b.lower())
    if keywords:
        for kw in keywords.split(","):
            kw = kw.strip()
            if kw and kw.lower() not in {t.lower() for t in tm_terms}:
                tm_terms.append(kw)
                explicit_terms.add(kw.lower())
    if max_tm_terms < 0:
        raise ValueError("max_tm_terms must be nonnegative")
    auto = [t for t in extract_candidate_trademark_terms(listing or ("" if tm_terms else product), max_terms=sys.maxsize)
            if t.lower() not in explicit_terms]
    tm_terms.extend(auto[:max_tm_terms])

    tm_root = (
        discover_uspto_tm_root()
        if (tm_terms or assignee or suspected_ip_list)
        else USPTO_TM_FALLBACK_ROOT
    )
    tm_results_map: Dict[str, Dict[str, Any]] = {}
    ip_tm_results_map: Dict[str, Dict[str, Any]] = {}

    def _search_design_with_preview() -> Dict[str, Any]:
        res = search_patents_multi(
            queries=design_queries,
            country=country,
            patent_type="DESIGN",
            after_year=after_year,
            limit=limit,
            prefer_ppubs=prefer_ppubs,
        )
        if preview_images != 0 and res and res.get("ok"):
            enrich_patent_images(res, max_previews=preview_images)
        return res

    with ThreadPoolExecutor(max_workers=8) as ex:
        fut_design = ex.submit(_search_design_with_preview)
        fut_utility = (
            ex.submit(
                search_patents,
                query=product,
                country=country,
                patent_type="PATENT",
                after_year=after_year,
                limit=limit,
                prefer_ppubs=prefer_ppubs,
            )
            if include_utility
            else None
        )
        fut_assignee = (
            ex.submit(
                search_patents,
                query="",
                country=country,
                patent_type="ALL",
                assignee=assignee,
                after_year=after_year,
                limit=limit,
                prefer_ppubs=prefer_ppubs,
            )
            if assignee
            else None
        )
        fut_owner_tm = (
            ex.submit(
                search_uspto_trademarks,
                term="",
                owner=assignee,
                live_only=True,
                exact=True,
                limit=5,
                service_root=tm_root,
            )
            if assignee
            else None
        )
        fut_cr = ex.submit(search_us_copyright, product, max(3, min(limit, 8)))
        fut_ip_cr = (
            ex.submit(search_us_copyright_multi, suspected_ip_list, max(6, min(limit, 10)))
            if suspected_ip_list
            else None
        )
        fut_tms = {
            ex.submit(
                search_uspto_trademarks,
                term=t,
                live_only=True,
                exact=True,
                nice_class=ic_norm if t.lower() not in explicit_terms else None,
                include_dead_fallback=(t.lower() in explicit_terms),
                limit=limit,
                service_root=tm_root,
            ): t
            for t in tm_terms
        }
        fut_ip_tms = {
            ex.submit(
                search_uspto_trademarks,
                term=ip_t,
                live_only=True,
                exact=True,
                nice_class=None,
                include_dead_fallback=True,
                limit=5,
                service_root=tm_root,
            ): ip_t
            for ip_t in suspected_ip_list
        }

        design_patents = fut_design.result()
        utility_patents = fut_utility.result() if fut_utility else None
        assignee_patents = fut_assignee.result() if fut_assignee else None
        if assignee_patents:
            enrich_mixed_patent_images(assignee_patents, preview_images)
        owner_trademarks = fut_owner_tm.result() if fut_owner_tm else None
        copyrights = fut_cr.result()
        suspected_ip_copyrights = fut_ip_cr.result() if fut_ip_cr else None
        for f, t in fut_tms.items():
            res = f.result()
            res["term"] = t
            res["is_explicit"] = t.lower() in explicit_terms
            tm_results_map[t] = res
        for f, ip_t in fut_ip_tms.items():
            res = f.result()
            res["term"] = ip_t
            res["is_explicit"] = True
            ip_tm_results_map[ip_t] = res

    trademarks = [tm_results_map[t] for t in tm_terms if t in tm_results_map]
    suspected_ip_trademarks = [ip_tm_results_map[t] for t in suspected_ip_list if t in ip_tm_results_map]
    links = build_verification_links(
        product, brand=brand or None, country=country, suspected_ip=suspected_ip_list or None
    )
    visual_hits = (
        detect_visual_ip_category(product, listing)
        if (enforce_visual_guard and not effective_ip_resemblance)
        else []
    )
    marketplace_signal = evaluate_marketplace_signals(
        listing_age_months=listing_age_months,
        fba_sellers=fba_sellers,
        zombie_suspected=zombie_suspected,
        shared_images=shared_images,
        ip_resemblance=effective_ip_resemblance,
        visual_ip_category_hits=visual_hits,
        visual_checked=visual_checked,
    )

    return {
        "meta": {
            "product": product,
            "country": country,
            "brand": brand,
            "assignee": assignee,
            "aliases": alias_list,
            "visual_pending": bool(visual_hits and not visual_checked),
            "omitted_terms": auto[max_tm_terms:],
            "suspected_ip": suspected_ip_list,
            "nice_class": ic_norm,
            "preview_images": preview_images,
            "elapsed_sec": round(time.monotonic() - t0, 2),
        },
        "marketplace_signal": marketplace_signal,
        "design_patents": design_patents,
        "assignee_patents": assignee_patents,
        "utility_patents": utility_patents,
        "trademarks": trademarks,
        "owner_trademarks": owner_trademarks,
        "copyrights": copyrights,
        "suspected_ip_copyrights": suspected_ip_copyrights,
        "suspected_ip_trademarks": suspected_ip_trademarks,
        "verification_links": links,
    }


def load_batch_items(
    products_arg: str = "", input_path: str = "", default_country: str = "US"
) -> List[Dict[str, Any]]:
    """Load batch candidate products from comma-separated string, CSV, or plain TXT file."""
    rows: List[Dict[str, Any]] = []
    if products_arg:
        for p in products_arg.split(","):
            p = p.strip()
            if p:
                rows.append({"product": p, "country": default_country})
    def flag(value):
        value = (value or "").strip().lower()
        if value not in ("", "0", "false", "no", "1", "true", "yes"):
            raise ValueError("Invalid boolean flag")
        return value in ("1", "true", "yes")

    if input_path:
        with open(input_path, "r", encoding="utf-8-sig") as fh:
            first_line = fh.readline()
            fh.seek(0)
            if input_path.lower().endswith(".csv") or "product" in next(csv.reader([first_line.lower()])):
                reader = csv.DictReader(fh, strict=True)
                names = [c.strip().lower() for c in reader.fieldnames or []]
                flags = {"visual_checked", "zombie_suspected", "ip_resemblance", "shared_images"}
                allowed = flags | {"product", "country", "brand", "assignee", "aliases", "suspected_ip",
                                   "listing_age_months", "fba_sellers", "listing", "keywords"}
                if "product" not in names or set(names) - allowed or len(names) != len(set(names)):
                    raise ValueError(f"Check CSV columns: {names}")
                reader.fieldnames = names
                for r in reader:
                    if None in r or None in r.values():
                        raise ValueError(f"CSV row {reader.line_num} has missing or extra fields")
                    prod = (r.get("product") or "").strip()
                    if not prod:
                        raise ValueError(f"Missing product at line {reader.line_num}")
                    age_raw = (r.get("listing_age_months") or "").strip()
                    fba_raw = (r.get("fba_sellers") or "").strip()
                    if (age_raw and (not math.isfinite(float(age_raw)) or float(age_raw) < 0)) or (fba_raw and int(fba_raw) < 0):
                        raise ValueError(f"Invalid age or count at line {reader.line_num}")
                    rows.append(
                        {
                            **{key: flag(r.get(key)) for key in flags},
                            "keywords": r.get("keywords", ""), "listing": r.get("listing", ""),
                            "product": prod,
                            "country": (r.get("country") or default_country).strip() or default_country,
                            "brand": (r.get("brand") or "").strip(),
                            "assignee": (r.get("assignee") or "").strip(),
                            "aliases": [a.strip() for a in (r.get("aliases") or "").split(";") if a.strip()],
                            "suspected_ip": [s.strip() for s in (r.get("suspected_ip") or "").split(";") if s.strip()],
                            "listing_age_months": float(age_raw) if age_raw else None,
                            "fba_sellers": int(fba_raw) if fba_raw else None,
                        }
                    )
            else:
                for line in fh:
                    prod = line.strip()
                    if prod and not prod.startswith("#"):
                        rows.append({"product": prod, "country": default_country})
    return rows


def format_batch_markdown(records: List[Dict[str, Any]], elapsed_sec: float) -> str:
    lines = [
        f"## 批量选品零成本 IP 排雷汇总（共 {len(records)} 款 · 总耗时 {elapsed_sec:.1f}s）",
        "",
        "| 风险评级 | 产品与地区 | 外观 / 发明 / 持有人专利 | 美国商标命中词 | 美国版权命中 | 核心风险线索 | 快速核验 |",
        "| :---: | :--- | :---: | :---: | :---: | :--- | :--- |",
    ]
    badge = {"HIGH": "🔴 HIGH", "MEDIUM": "🟠 MEDIUM", "LOW": "🟢 LOW"}
    for rec in records:
        tier = rec["risk_tier"]
        meta = rec["scan"]["meta"]
        dp = rec["scan"].get("design_patents") or {}
        dp_str = str(dp.get("total", 0)) if dp.get("ok") else "异常"
        tm_hits = sum(
            1 for t in (rec["scan"].get("trademarks") or []) if t.get("ok") and t.get("total", 0) > 0
        )
        cr = rec["scan"].get("copyrights") or {}
        cr_str = str(cr.get("total", 0)) if cr.get("ok") else "异常"
        links = rec["scan"].get("verification_links") or {}
        quick = f"[外观]({links.get('google_patents_design', '')})"
        if links.get("amazon_search"):
            quick += f" / [前台]({links['amazon_search']})"
        for key in ("utility_patents", "assignee_patents"):
            item = rec["scan"].get(key)
            dp_str += " / " + ("未查" if not item else str(item["total"]) if item.get("ok") else "异常")
        if not rec["scan"].get("trademarks"):
            tm_hits = "未查"
        if meta.get("country", "US") != "US":
            quick += " 当地商标与版权待查"
        lines.append(
            f"| {badge.get(tier, tier)} | `{meta['product']}` ({meta.get('country', 'US')}) | {dp_str} | {tm_hits} | {cr_str} | {rec['risk_reason']} | {quick} |"
        )
    lines.append("")
    lines.append(
        "> ⚠️ 批量初筛用于快速淘汰明显高危品；对拟重点开发的 `LOW`/`MEDIUM` 款，建议再用 `scan --aliases --assignee` 做深度复核并人工看外观图。"
    )
    return "\n".join(lines)


def cmd_scan(args: argparse.Namespace) -> Dict[str, Any]:
    aliases = [a.strip() for a in args.aliases.split(",") if a.strip()] if getattr(args, "aliases", "") else []
    suspected_ip = (
        [s.strip() for s in args.suspected_ip.split(",") if s.strip()]
        if getattr(args, "suspected_ip", "")
        else []
    )
    return run_single_scan(
        product=args.product,
        country=args.country,
        brand=args.brand,
        assignee=args.assignee,
        aliases=aliases,
        suspected_ip=suspected_ip,
        keywords=args.keywords,
        listing=args.listing,
        nice_class=args.ic,
        after_year=args.after_year,
        listing_age_months=args.listing_age_months,
        fba_sellers=args.fba_sellers,
        zombie_suspected=args.zombie_suspected,
        shared_images=args.shared_images,
        ip_resemblance=args.ip_resemblance,
        visual_checked=args.visual_checked,
        prefer_ppubs=args.ppubs_first,
        limit=args.limit,
        max_tm_terms=args.max_tm_terms,
        preview_images=getattr(args, "preview_images", -1),
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-cost, zero-API-key IP infringement pre-screening CLI."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # scan
    p_scan = sub.add_parser("scan", help="Run concurrent patent + trademark + copyright pre-screen")
    p_scan.add_argument("--product", required=True, help="English product name / core keyword")
    p_scan.add_argument("--aliases", default="", help="Comma-separated patent synonym terms to merge & deduplicate")
    p_scan.add_argument("--suspected-ip", default="", help="Comma-separated suspected character/franchise/IP terms spotted visually (auto-checks US Copyright + cross-class USPTO Trademarks)")
    p_scan.add_argument("--country", default="US", help="Target patent country (US, EP, DE, GB, JP, CN, ALL)")
    p_scan.add_argument("--brand", default="", help="Brand or competitor brand name to check in USPTO")
    p_scan.add_argument("--assignee", default="", help="Competitor company/inventor/owner name for patent & trademark reverse lookup")
    p_scan.add_argument("--keywords", default="", help="Comma-separated extra trademark words to check")
    p_scan.add_argument("--listing", default="", help="Listing title/bullets text to auto-extract risky brand terms")
    p_scan.add_argument("--ic", default="", help="Optional Nice classification (e.g., 21 or 021) to filter Listing trademark checks")
    p_scan.add_argument("--after-year", type=int, default=None, help="Filter patents with priority after YYYY")
    p_scan.add_argument("--listing-age-months", type=float, default=None, help="Earliest verified Amazon listing age in months")
    p_scan.add_argument("--fba-sellers", type=int, default=None, help="Count of distinct brands selling the same mold via FBA")
    p_scan.add_argument("--zombie-suspected", action="store_true", help="Flag if Date First Available is much older than first matching photo review")
    p_scan.add_argument("--shared-images", action="store_true", help="Flag if multiple distinct sellers share identical main product images")
    p_scan.add_argument("--ip-resemblance", action="store_true", help="Flag if product visually resembles a known cartoon/film/game IP (overrides benign public-mold downgrade)")
    p_scan.add_argument("--visual-checked", action="store_true", help="Confirm main product image was visually checked and has no hidden character/franchise IP resemblance")
    p_scan.add_argument("--ppubs-first", action="store_true", help="Query official USPTO PPUBS before Google Patents for US searches to skip 503 latency")
    p_scan.add_argument("--preview-images", type=int, default=-1, help="Number of design patent cover thumbnails to fetch and show inline (-1 for all displayed items, 0 to disable)")
    p_scan.add_argument("--limit", type=int, default=8, help="Max results per section")
    p_scan.add_argument("--max-tm-terms", type=int, default=8, help="Max automatic trademark terms (explicit terms are always checked)")
    p_scan.add_argument("--format", choices=["markdown", "json"], default="markdown")

    # batch
    p_batch = sub.add_parser("batch", help="Batch-screen multiple candidate products concurrently")
    p_batch.add_argument("--products", default="", help="Comma-separated English product names")
    p_batch.add_argument("--input", dest="input_path", default="", help="Path to CSV (with product header) or plain TXT file")
    p_batch.add_argument("--country", default="US", help="Default target patent country")
    p_batch.add_argument("--ppubs-first", action="store_true", help="Query official USPTO PPUBS before Google Patents for US searches")
    p_batch.add_argument("--limit", type=int, default=5, help="Max results per product")
    p_batch.add_argument("--format", choices=["markdown", "json"], default="markdown")

    # trademark
    p_tm = sub.add_parser("trademark", help="Query USPTO Trademark Search (keyless)")
    p_tm.add_argument("--term", default="", help="Wordmark to check")
    p_tm.add_argument("--owner", default="", help="Owner/company name to reverse-lookup (auto-flips First Last <-> Last, First)")
    p_tm.add_argument("--listing", default="", help="Auto-extract and batch-check terms from Listing text")
    p_tm.add_argument("--ic", default="", help="Optional Nice classification (e.g., 21 or 021)")
    p_tm.add_argument("--goods", default="", help="Optional goods/services keyword filter (USPTO GS field, e.g., balloon)")
    p_tm.add_argument("--exact-only", action="store_true", help="Return only exact standalone wordmark matches")
    p_tm.add_argument("--include-dead", action="store_true", help="Include dead/abandoned marks")
    p_tm.add_argument("--fuzzy", action="store_true", help="Use non-exact query match")
    p_tm.add_argument("--limit", type=int, default=10)
    p_tm.add_argument("--format", choices=["markdown", "json"], default="json")

    # patent
    p_pat = sub.add_parser("patent", help="Query Google Patents / USPTO PPUBS (keyless)")
    p_pat.add_argument("--query", "--product", dest="query", default="", help="Product keywords")
    p_pat.add_argument("--assignee", default="", help="Assignee / company / inventor")
    p_pat.add_argument("--country", default="US", help="US, EP, DE, GB, JP, CN, ALL")
    p_pat.add_argument("--type", dest="patent_type", default="DESIGN", choices=["DESIGN", "PATENT", "ALL"])
    p_pat.add_argument("--after-year", type=int, default=None)
    p_pat.add_argument("--ppubs-first", action="store_true", help="Query official USPTO PPUBS before Google Patents for US searches")
    p_pat.add_argument("--preview-images", type=int, default=-1, help="Number of design patent cover thumbnails to fetch and show inline (-1 for all displayed items, 0 to disable)")
    p_pat.add_argument("--limit", type=int, default=10)
    p_pat.add_argument("--format", choices=["markdown", "json"], default="json")

    # copyright
    p_cr = sub.add_parser("copyright", help="Query US Copyright Office Public Records (keyless)")
    p_cr.add_argument("--query", required=True, help="Keywords / title / claimant")
    p_cr.add_argument("--limit", type=int, default=10)
    p_cr.add_argument("--format", choices=["markdown", "json"], default="json")

    args = parser.parse_args(argv)
    try:
        normalize_nice_class(getattr(args, "ic", ""))
    except ValueError as exc:
        parser.error(str(exc))
    if args.limit < 1 or getattr(args, "max_tm_terms", 0) < 0:
        parser.error("limit must be positive and max-tm-terms nonnegative")
    if args.command == "scan":
        if args.listing_age_months is not None and (
                not math.isfinite(args.listing_age_months) or args.listing_age_months < 0):
            parser.error("--listing-age-months must be finite and nonnegative")
        if args.fba_sellers is not None and args.fba_sellers < 0:
            parser.error("--fba-sellers must be nonnegative")
    if args.command == "trademark":
        if not (args.term.strip() or args.owner.strip() or args.listing.strip()):
            parser.error("Expected --term, --owner or --listing")
        if args.exact_only and not (args.term.strip() or args.listing.strip()):
            parser.error("--exact-only requires --term or --listing")
        if args.listing and args.term:
            parser.error("choose --term or --listing")
    incomplete = False

    if args.command == "scan":
        out = cmd_scan(args)
        out["coverage_gaps"] = coverage_gaps(out)
        incomplete = bool(out["coverage_gaps"])
        if args.format == "markdown":
            print(format_markdown_report(out))
        else:
            print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.command == "batch":
        t0 = time.monotonic()
        try:
            items = load_batch_items(args.products, args.input_path, default_country=args.country)
        except (ValueError, OSError, csv.Error) as exc:
            parser.error(str(exc))
        if not items:
            print("No candidate products provided via --products or --input.", file=sys.stderr)
            return 2
        records: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=min(4, len(items))) as ex:
            futs = [
                ex.submit(
                    run_single_scan,
                    product=it["product"],
                    country=it.get("country", args.country),
                    brand=it.get("brand", ""),
                    assignee=it.get("assignee", ""),
                    aliases=it.get("aliases"),
                    suspected_ip=it.get("suspected_ip"),
                    listing_age_months=it.get("listing_age_months"),
                    fba_sellers=it.get("fba_sellers"),
                    enforce_visual_guard=True,
                    **{key: it[key] for key in ("listing", "keywords", "visual_checked", "shared_images",
                                               "ip_resemblance", "zombie_suspected") if key in it},
                    prefer_ppubs=args.ppubs_first,
                    limit=args.limit,
                    max_tm_terms=3,
                    include_utility=True,
                    preview_images=0,
                )
                for it in items
            ]
            for f in as_completed(futs):
                scan_res = f.result()
                tier, score, reason = compute_overall_risk(scan_res)
                scan_res["coverage_gaps"] = coverage_gaps(scan_res)
                incomplete |= bool(scan_res["coverage_gaps"])
                records.append(
                    {"risk_tier": tier, "risk_score": score, "risk_reason": reason, "scan": scan_res}
                )
        records.sort(key=lambda r: (-r["risk_score"], r["scan"]["meta"]["product"]))
        elapsed = round(time.monotonic() - t0, 2)
        if args.format == "markdown":
            print(format_batch_markdown(records, elapsed))
        else:
            print(json.dumps({"elapsed_sec": elapsed, "records": records}, ensure_ascii=False, indent=2))
    elif args.command == "trademark":
        tm_root = discover_uspto_tm_root()
        if args.listing:
            terms = extract_candidate_trademark_terms(args.listing, max_terms=sys.maxsize)
            out_list: List[Dict[str, Any]] = []
            for t in terms:
                r = search_uspto_trademarks(
                    term=t,
                    live_only=not args.include_dead,
                    exact=not args.fuzzy,
                    nice_class=args.ic or None,
                    limit=args.limit,
                    owner=args.owner or None,
                    goods=args.goods or None,
                    exact_only=args.exact_only,
                    service_root=tm_root,
                )
                r["term"] = t
                out_list.append(r)
            incomplete = not out_list or any(_incomplete(tm) for tm in out_list)
            if args.format == "markdown":
                print(
                    "\n".join(
                        format_trademarks_markdown(
                            out_list,
                            nice_class=normalize_nice_class(args.ic),
                            heading="美国商标实时核查（Listing 批量词标）",
                        )
                    )
                )
            else:
                print(json.dumps(out_list, ensure_ascii=False, indent=2))
        else:
            out = search_uspto_trademarks(
                term=args.term,
                owner=args.owner or None,
                live_only=not args.include_dead,
                exact=not args.fuzzy,
                nice_class=args.ic or None,
                goods=args.goods or None,
                exact_only=args.exact_only,
                include_dead_fallback=(not args.include_dead and bool(args.term)),
                limit=args.limit,
                service_root=tm_root,
            )
            if args.format == "markdown":
                if args.owner and not args.term:
                    print(
                        "\n".join(
                            format_trademarks_markdown(
                                [],
                                owner_tms=out,
                                nice_class=normalize_nice_class(args.ic),
                                heading=f"美国商标持有人反查：`{args.owner}`",
                            )
                        )
                    )
                else:
                    row = dict(out)
                    row["term"] = args.term or args.owner
                    status_scope = "含 Live 与 Dead" if args.include_dead else "仅有效 Live"
                    goods_note = f" · 商品词 `{args.goods}`" if args.goods else ""
                    print(
                        "\n".join(
                            format_trademarks_markdown(
                                [row],
                                nice_class=normalize_nice_class(args.ic),
                                heading=f"美国商标实时核查：`{args.term}`（{status_scope}{goods_note}）",
                                detail_items=True,
                            )
                        )
                    )
            else:
                print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.command == "patent":
        out = search_patents(
            query=args.query,
            country=args.country,
            patent_type=args.patent_type,
            assignee=args.assignee or None,
            after_year=args.after_year,
            limit=args.limit,
            prefer_ppubs=args.ppubs_first,
        )
        preview_n = getattr(args, "preview_images", -1)
        if args.patent_type == "DESIGN" and preview_n != 0:
            enrich_patent_images(out, max_previews=preview_n)
        elif args.patent_type == "ALL":
            enrich_mixed_patent_images(out, preview_n)
        if args.format == "markdown":
            title_lbl = f"专利检索：`{args.query or args.assignee}`（{args.country} · {args.patent_type}）"
            print(
                "\n".join(
                    format_patents_markdown(
                        out,
                        heading=title_lbl,
                        as_table=True,
                        preview_images=preview_n if args.patent_type != "PATENT" else 0,
                    )
                )
            )
        else:
            print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.command == "copyright":
        out = search_us_copyright(query=args.query, limit=args.limit)
        if args.format == "markdown":
            print("\n".join(format_copyrights_markdown(out, heading=f"美国版权局检索：`{args.query}`")))
        else:
            print(json.dumps(out, ensure_ascii=False, indent=2))

    if args.command in ("copyright", "patent") or (args.command == "trademark" and not args.listing):
        incomplete = _incomplete(out)
    return 1 if incomplete else 0


if __name__ == "__main__":
    raise SystemExit(main())
