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
    "red", "blue", "green", "pink", "gray", "grey", "silver", "gold", "clear",
    "transparent", "home", "kitchen", "office", "car", "travel", "outdoor",
    "indoor", "portable", "foldable", "adjustable", "universal", "compatible",
    "holder", "stand", "mount", "case", "cover", "bag", "box", "rack", "hook",
    "light", "led", "usb", "kit", "tool", "tools", "gift", "gifts", "men",
    "women", "kids", "baby", "dog", "cat", "pet", "waterproof", "silicone",
    "plastic", "metal", "steel", "stainless", "aluminum", "wood", "wooden",
    "leather", "glass", "magnetic", "wireless", "rechargeable", "electric",
    "smart", "auto", "automatic", "manual", "multi", "function", "multifunction",
    "use", "used", "using", "easy", "install", "storage", "organizer", "shelf",
    "phone", "base", "desk", "table", "wall", "clip", "strap", "ring", "cable",
    "charger", "charging", "adapter", "screen", "display", "battery", "power",
    "style", "design", "size", "color", "model", "version", "type", "grade",
}

_STATE_LOCK = threading.Lock()
_GP_CIRCUIT_BROKEN = False
_TM_ROOT_CACHE: Optional[str] = None
_PPUBS_SESSION_CACHE: Optional[Tuple[str, int]] = None


def reset_runtime_caches() -> None:
    """Reset process-level caches (primarily for unit tests)."""
    global _GP_CIRCUIT_BROKEN, _TM_ROOT_CACHE, _PPUBS_SESSION_CACHE
    with _STATE_LOCK:
        _GP_CIRCUIT_BROKEN = False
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
            cmd.append(url)
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 3)
                if proc.returncode == 0 and proc.stdout:
                    return 200, proc.stdout, None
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


def build_uspto_tm_query(
    term: str,
    owner: Optional[str] = None,
    live_only: bool = True,
    exact: bool = True,
) -> str:
    parts: List[str] = []
    if term:
        escaped = term.replace('"', '\\"').strip()
        if exact:
            parts.append(f'CM:"{escaped}"')
        else:
            parts.append(f"CM:({escaped})")
    if owner:
        escaped_owner = owner.replace('"', '\\"').strip()
        parts.append(f'ON:"{escaped_owner}"')
    if live_only:
        parts.append("LD:true")
    return " AND ".join(parts) if parts else "LD:true"


def search_uspto_trademarks(
    term: str = "",
    owner: Optional[str] = None,
    live_only: bool = True,
    exact: bool = True,
    limit: int = 10,
    service_root: Optional[str] = None,
) -> Dict[str, Any]:
    root = service_root or discover_uspto_tm_root()
    endpoint = root.rstrip("/") + "/tmsearch"
    qs = build_uspto_tm_query(term=term, owner=owner, live_only=live_only, exact=exact)
    payload = {
        "query": {"bool": {"must": [{"query_string": {"query": qs}}]}},
        "size": max(1, min(limit, 50)),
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
            "items": [],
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
            "items": [],
        }

    hits_block = data.get("hits") or {}
    total = int(hits_block.get("totalValue") or 0)
    items: List[Dict[str, Any]] = []
    for h in hits_block.get("hits") or []:
        src = h.get("source") or {}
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
        gs = src.get("goodsAndServices") or []
        if isinstance(gs, str):
            gs = [gs]
        items.append(
            {
                "serial_number": serial,
                "registration_number": reg_num,
                "wordmark": src.get("wordmark") or src.get("markIdentification") or "",
                "alive": bool(src.get("alive")),
                "status": src.get("status") or src.get("statusDescription") or "",
                "owners": owners[:3],
                "classes": [str(c) for c in ic_raw[:6]],
                "filed_date": str(src.get("filedDate") or "")[:10],
                "registration_date": str(src.get("registrationDate") or "")[:10],
                "goods_services": (gs[0][:220] if gs else ""),
                "tsdr_url": f"https://tsdr.uspto.gov/#caseNumber={serial}&caseSearchType=US_APPLICATION&caseType=DEFAULT&searchType=statusSearch"
                if serial
                else "",
            }
        )

    return {
        "source": "USPTO Trademark Search",
        "query": qs,
        "ok": True,
        "error": None,
        "total": total,
        "items": items,
    }


def extract_candidate_trademark_terms(text: str, max_terms: int = 12) -> List[str]:
    """Extract distinctive single tokens and 2-word capitalized/brand-like phrases from a Listing."""
    if not text:
        return []
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", text)
    seen = set()
    candidates: List[str] = []

    # First pass: ALL-CAPS or CamelCase tokens (high brand-name signal)
    for tok in tokens:
        low = tok.lower().strip("'-")
        if len(low) < 3 or low in STOPWORDS or low in seen:
            continue
        is_all_caps = tok.isupper() and len(tok) >= 3
        is_camel = bool(re.search(r"[a-z][A-Z]", tok))
        if is_all_caps or is_camel:
            seen.add(low)
            candidates.append(tok)

    # Second pass: remaining non-stopword tokens
    for tok in tokens:
        low = tok.lower().strip("'-")
        if len(low) < 4 or low in STOPWORDS or low in seen:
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
        q_clean = re.sub(r"\s+", "+", query.strip())
        params.append(f"q=({q_clean})")
    if assignee:
        a_clean = re.sub(r"\s+", "+", assignee.strip())
        params.append(f"assignee={a_clean}")
    if country and country.upper() != "ALL":
        params.append(f"country={country.upper()}")
    if patent_type and patent_type.upper() in ("DESIGN", "PATENT"):
        params.append(f"type={patent_type.upper()}")
    if after_year:
        params.append(f"after=priority:{after_year}0101")
    params.append(f"num={max(1, min(limit, 30))}")
    return "&".join(params)


def search_google_patents(
    query: str = "",
    country: str = "US",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
    limit: int = 10,
) -> Dict[str, Any]:
    global _GP_CIRCUIT_BROKEN
    inner_qs = build_google_patents_query(
        query=query,
        country=country,
        patent_type=patent_type,
        assignee=assignee,
        after_year=after_year,
        limit=limit,
    )
    with _STATE_LOCK:
        if _GP_CIRCUIT_BROKEN:
            return {
                "source": "Google Patents",
                "query": inner_qs,
                "ok": False,
                "error": "Skipped (Google Patents rate-limited in this run)",
                "total": 0,
                "items": [],
            }
    url = f"{GOOGLE_PATENTS_XHR}?url={urllib.parse.quote(inner_qs, safe='')}&exp="
    status, raw, err = http_request(
        url, headers={"Accept": "application/json"}, timeout=8, retries=0, retry_on_503=False
    )
    if status in (429, 503):
        with _STATE_LOCK:
            _GP_CIRCUIT_BROKEN = True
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

    results = data.get("results") or {}
    total = int(results.get("total_num_results") or 0)
    clusters = results.get("cluster") or []
    items: List[Dict[str, Any]] = []
    for cl in clusters:
        for res in cl.get("result") or []:
            pat = res.get("patent") or {}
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
    """Create or reuse process-wide anonymous USPTO PPUBS session."""
    global _PPUBS_SESSION_CACHE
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


def build_ppubs_query(
    query: str = "",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
) -> str:
    parts: List[str] = []
    if query:
        clean_q = re.sub(r"[^A-Za-z0-9\s-]", " ", query).strip()
        clean_q = re.sub(r"\s+", " ", clean_q)
        if clean_q:
            parts.append(f'("{clean_q}").ti.')
    if assignee:
        clean_a = assignee.replace('"', "").strip()
        parts.append(f'("{clean_a}").as.')
    if patent_type.upper() == "DESIGN":
        parts.append("D$.pn.")
    elif patent_type.upper() == "PATENT":
        parts.append("NOT D$.pn.")
    if after_year:
        parts.append(f"@pd>={after_year}0101")
    return " AND ".join(parts) if parts else "D$.pn."


def search_uspto_ppubs(
    query: str = "",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
    limit: int = 10,
) -> Dict[str, Any]:
    brs_q = build_ppubs_query(
        query=query, patent_type=patent_type, assignee=assignee, after_year=after_year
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
    # Step 1: register query via /api/searches/counts
    c_status, _, c_err = http_request(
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

    total = int(data.get("numFound") or 0)
    items: List[Dict[str, Any]] = []
    for pat in (data.get("patents") or [])[:limit]:
        raw_id = str(pat.get("patentNumber") or pat.get("documentId") or "").strip()
        pub_num = raw_id
        if pub_num and not pub_num.upper().startswith("US"):
            pub_num = "US" + pub_num
        inv = pat.get("inventorName") or ""
        if isinstance(inv, list):
            inv = ", ".join(str(x) for x in inv[:3])
        asg = pat.get("assigneeName") or ""
        if isinstance(asg, list):
            asg = ", ".join(str(x) for x in asg[:3])
        items.append(
            {
                "publication_number": pub_num,
                "title": strip_html(str(pat.get("inventionTitle") or "")),
                "assignee": strip_html(str(asg)) or strip_html(str(inv)),
                "inventor": strip_html(str(inv)),
                "filing_date": str(pat.get("applicationFilingDate") or "")[:10],
                "grant_date": str(pat.get("datePublished") or "")[:10],
                "publication_date": str(pat.get("datePublished") or "")[:10],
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


def search_patents(
    query: str = "",
    country: str = "US",
    patent_type: str = "DESIGN",
    assignee: Optional[str] = None,
    after_year: Optional[int] = None,
    limit: int = 10,
) -> Dict[str, Any]:
    """Use Google Patents first for global/thumbnail support; fallback to official USPTO PPUBS for US."""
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
            return ppubs
    return gp


def merge_patent_results(results: List[Dict[str, Any]], limit: int = 10) -> Dict[str, Any]:
    """Merge multiple patent query results (primary + synonym aliases) and deduplicate by publication_number."""
    if not results:
        return {"source": "Patent DB", "query": "", "ok": False, "error": "No queries", "total": 0, "items": []}
    ok_any = any(r.get("ok") for r in results)
    sources = sorted({str(r.get("source") or "") for r in results if r.get("ok") and r.get("source")})
    queries = [str(r.get("query") or "") for r in results if r.get("query")]
    errors = [str(r.get("error")) for r in results if not r.get("ok") and r.get("error")]

    seen = set()
    merged_items: List[Dict[str, Any]] = []
    total_sum = 0
    for r in results:
        if r.get("ok"):
            total_sum += int(r.get("total") or 0)
        for it in r.get("items") or []:
            key = (it.get("publication_number") or it.get("title") or "").upper()
            if not key or key in seen:
                continue
            seen.add(key)
            merged_items.append(it)
            if len(merged_items) >= limit:
                break
        if len(merged_items) >= limit:
            break

    return {
        "source": " + ".join(sources) if sources else str(results[0].get("source") or "Patent DB"),
        "query": " | ".join(queries),
        "ok": ok_any,
        "error": None if ok_any else ("; ".join(errors[:2]) or "All patent queries failed"),
        "total": total_sum,
        "items": merged_items,
    }


def search_patents_multi(
    queries: List[str],
    country: str = "US",
    patent_type: str = "DESIGN",
    after_year: Optional[int] = None,
    limit: int = 10,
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
            )
            for q in clean_queries
        ]
        for f in as_completed(futs):
            results.append(f.result())
    return merge_patent_results(results, limit=limit)


def search_us_copyright(query: str, limit: int = 8) -> Dict[str, Any]:
    q_enc = urllib.parse.quote(query.strip())
    url = (
        f"{US_COPYRIGHT_API}?page_number=1&query={q_enc}"
        f"&records_per_page={max(1, min(limit, 25))}"
    )
    status, raw, err = http_request(url, headers={"Accept": "application/json"})
    if err or status != 200:
        return {
            "source": "US Copyright Office",
            "query": query,
            "ok": False,
            "error": err or f"HTTP {status}",
            "total": 0,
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
            "items": [],
        }

    meta = data.get("metadata") or {}
    total = int(meta.get("hit_count") or 0)
    items: List[Dict[str, Any]] = []
    for entry in (data.get("data") or [])[:limit]:
        hit = entry.get("hit") or {}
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
        items.append(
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

    return {
        "source": "US Copyright Office",
        "query": query,
        "ok": True,
        "error": None,
        "total": total,
        "items": items,
    }


def build_verification_links(
    product: str,
    brand: Optional[str] = None,
    country: str = "US",
) -> Dict[str, str]:
    q_prod = urllib.parse.quote(product.strip())
    q_brand = urllib.parse.quote((brand or product).strip())
    gp_design_qs = build_google_patents_query(
        query=product, country=country, patent_type="DESIGN", limit=20
    )
    gp_utility_qs = build_google_patents_query(
        query=product, country=country, patent_type="PATENT", limit=20
    )
    return {
        "google_patents_design": f"https://patents.google.com/?{gp_design_qs}",
        "google_patents_utility": f"https://patents.google.com/?{gp_utility_qs}",
        "uspto_patent_public_search": "https://ppubs.uspto.gov/pubwebapp/",
        "uspto_trademark_search": "https://tmsearch.uspto.gov/",
        "wipo_design_db": "https://designdb.wipo.int/designdb/en/index.jsp",
        "wipo_brand_db": f"https://branddb.wipo.int/en/quicksearch?by=brandName&v={q_brand}",
        "euipo_esearch_image": "https://euipo.europa.eu/eSearch/",
        "euipo_tmview": "https://www.tmdn.org/tmview/",
        "us_copyright_portal": f"https://publicrecords.copyright.gov/search?query={q_prod}",
        "google_lens": "https://lens.google.com/",
        "amazon_us_search": f"https://www.amazon.com/s?k={q_prod}",
    }


def evaluate_marketplace_signals(
    listing_age_months: Optional[float] = None,
    fba_sellers: Optional[int] = None,
    zombie_suspected: bool = False,
) -> Optional[Dict[str, Any]]:
    """Cross-evaluate Amazon listing age and FBA seller structure as an auxiliary IP risk signal."""
    if listing_age_months is None and fba_sellers is None and not zombie_suspected:
        return None

    notes: List[str] = []
    if zombie_suspected:
        return {
            "level": "时间信号失效（需核验真实首评）",
            "summary": "检测到疑似老链接换款/合并僵尸，详情页 Date First Available 不可信。",
            "action": "请以该款产品最早出现对应图片评论的日期为准，再重新评估是否存在审查盲区。",
            "notes": ["老链接翻新/合并僵尸会人为拉长上架时间，不能作为现有设计抗辩依据。"],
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

    return {
        "level": level,
        "summary": summary,
        "action": action,
        "notes": notes,
    }


def compute_overall_risk(scan_result: Dict[str, Any]) -> Tuple[str, int, str]:
    """Compute a deterministic risk tier (HIGH/MEDIUM/LOW) and brief rationale for batch ranking."""
    reasons: List[str] = []
    score = 1

    mkt = scan_result.get("marketplace_signal")
    if mkt and ("极高风险" in mkt.get("level", "") or "高风险" in mkt.get("level", "")):
        score = max(score, 3)
        reasons.append(mkt["level"])

    dp = scan_result.get("design_patents") or {}
    if dp.get("ok") and dp.get("total", 0) >= 20:
        score = max(score, 3)
        reasons.append(f"外观专利密集({dp['total']})")
    elif dp.get("ok") and dp.get("total", 0) > 0:
        score = max(score, 2)
        reasons.append(f"外观命中({dp['total']})")

    tm_hits = [
        f"{t.get('term')}({t.get('total')})"
        for t in (scan_result.get("trademarks") or [])
        if t.get("ok") and t.get("total", 0) > 0
    ]
    if tm_hits:
        score = max(score, 2)
        reasons.append("Live商标:" + ",".join(tm_hits[:2]))

    cr = scan_result.get("copyrights") or {}
    va_count = sum(1 for it in (cr.get("items") or []) if str(it.get("class") or "").startswith("VA"))
    if va_count > 0:
        score = max(score, 2)
        reasons.append(f"VA视觉版权({va_count}+)")

    tier = {3: "HIGH", 2: "MEDIUM", 1: "LOW"}[score]
    return tier, score, "；".join(reasons) if reasons else "未检出明显公开冲突（仍须人工图搜）"


def format_markdown_report(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    meta = result.get("meta") or {}
    elapsed = meta.get("elapsed_sec")
    elapsed_str = f" · 耗时 {elapsed:.1f}s" if isinstance(elapsed, (int, float)) else ""
    lines.append(
        f"## 零成本 IP 侵权初筛结果：`{meta.get('product', '')}`"
        + (f"（站点：{meta.get('country', 'US')}{elapsed_str}）" if meta.get("country") else "")
    )
    if meta.get("aliases"):
        lines.append(f"- **已扩展专利同义词**：`{'`, `'.join(meta['aliases'])}`")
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

    # 1. Design Patents
    dp = result.get("design_patents")
    if dp:
        lines.append(
            f"### 1. 外观设计专利（{dp.get('source', 'Patent DB')} · 命中 {dp.get('total', 0)} 条，展示前 {len(dp.get('items', []))} 条）"
        )
        if not dp.get("ok"):
            lines.append(f"- ⚠️ 查询异常：{dp.get('error')}")
        elif not dp.get("items"):
            lines.append("- 未检出直接匹配的公开外观专利（仍需结合图搜与审查盲区复核）。")
        else:
            lines.append("| 专利号 | 标题 | 持有人 | 申请/授权日 | 链接 |")
            lines.append("| :--- | :--- | :--- | :--- | :--- |")
            for it in dp["items"]:
                dates = f"{it['filing_date']} / {it['grant_date'] or it['publication_date']}"
                link_parts = []
                if it["patent_url"]:
                    link_parts.append(f"[详情]({it['patent_url']})")
                if it["thumbnail_url"]:
                    link_parts.append(f"[外观图]({it['thumbnail_url']})")
                lines.append(
                    f"| `{it['publication_number']}` | {it['title'][:50]} | {it['assignee'][:32] or '-'} | {dates} | {' / '.join(link_parts)} |"
                )
        lines.append("")

    # 2. Competitor / Assignee reverse lookup
    ap = result.get("assignee_patents")
    if ap:
        lines.append(
            f"### 2. 竞品/持有人名下专利反查（命中 {ap.get('total', 0)} 条）"
        )
        if not ap.get("ok"):
            lines.append(f"- ⚠️ 查询异常：{ap.get('error')}")
        elif not ap.get("items"):
            lines.append("- 该持有人名下未检出匹配专利（建议换公司主体名/法定代表人拼音复查）。")
        else:
            for it in ap["items"]:
                lines.append(
                    f"- `{it['publication_number']}` **{it['title']}**（持有人：{it['assignee']}，申请日：{it['filing_date']}）[详情]({it['patent_url']})"
                    + (f" / [外观图]({it['thumbnail_url']})" if it["thumbnail_url"] else "")
                )
        lines.append("")

    # 3. Utility Patents
    up = result.get("utility_patents")
    if up:
        lines.append(
            f"### 3. 发明/实用专利（{up.get('source', 'Patent DB')} · 命中 {up.get('total', 0)} 条，展示前 {len(up.get('items', []))} 条）"
        )
        if not up.get("ok"):
            lines.append(f"- ⚠️ 查询异常：{up.get('error')}")
        elif not up.get("items"):
            lines.append("- 未检出直接匹配的公开实用/发明专利。")
        else:
            for it in up["items"]:
                lines.append(
                    f"- `{it['publication_number']}` **{it['title']}**（{it['assignee'] or '未知持有人'}，申请日 {it['filing_date']}）[详情]({it['patent_url']})"
                )
        lines.append("")

    # 4. Trademarks
    tm_list = result.get("trademarks") or []
    if tm_list:
        lines.append("### 4. 美国商标实时核查（USPTO Trademark Search · 仅有效 Live）")
        lines.append("| 检索词 | Live 命中数 | 代表性有效商标 / 尼斯分类 / 持有人 |")
        lines.append("| :--- | :---: | :--- |")
        for tm in tm_list:
            term = tm.get("term", "")
            if not tm.get("ok"):
                lines.append(f"| `{term}` | - | ⚠️ 查询异常：{tm.get('error')} |")
                continue
            total = tm.get("total", 0)
            items = tm.get("items") or []
            if not items:
                lines.append(f"| `{term}` | 0 | 未检出精准匹配的 Live 商标 |")
            else:
                top = items[0]
                cls = ",".join(top.get("classes") or []) or "-"
                own = ", ".join(top.get("owners") or [])[:36] or "-"
                sn = top.get("serial_number", "")
                tsdr = f"[TSDR]({top['tsdr_url']})" if top.get("tsdr_url") else ""
                lines.append(
                    f"| `{term}` | **{total}** | `{top.get('wordmark') or term}`（Class {cls} · {own} · SN {sn} {tsdr}） |"
                )
        lines.append("")

    # 5. Copyrights
    cr = result.get("copyrights")
    if cr:
        lines.append(
            f"### 5. 美国版权局登记记录（命中 {cr.get('total', 0)} 条，展示前 {len(cr.get('items', []))} 条）"
        )
        if not cr.get("ok"):
            lines.append(f"- ⚠️ 查询异常：{cr.get('error')}")
        elif not cr.get("items"):
            lines.append("- 未检出直接匹配的版权登记记录。")
        else:
            for it in cr["items"]:
                clm = ", ".join(it.get("claimants") or []) or "未披露"
                lines.append(
                    f"- `{it['registration_number']}`（{it['class'] or '登记'}）**{it['title'] or '无标题'}** · 权利人：{clm} · {it['date']} [记录]({it['record_url']})"
                )
        lines.append("")

    # 6. Direct Verification Links
    links = result.get("verification_links") or {}
    if links:
        lines.append("### 6. 人工深挖与以图搜图直达入口")
        lines.append(
            f"- 外观图比对：[Google Patents 外观]({links['google_patents_design']}) · "
            f"[WIPO 全球外观库]({links['wipo_design_db']}) · "
            f"[EUIPO 欧洲以图搜图]({links['euipo_esearch_image']}) · "
            f"[Google Lens]({links['google_lens']})"
        )
        lines.append(
            f"- 商标/版权复核：[USPTO 商标库]({links['uspto_trademark_search']}) · "
            f"[WIPO 全球商标]({links['wipo_brand_db']}) · "
            f"[欧盟 TMview]({links['euipo_tmview']}) · "
            f"[美国版权局]({links['us_copyright_portal']})"
        )
        lines.append(
            f"- 前台与预警核查：[亚马逊前台]({links['amazon_us_search']}) · "
            f"微信搜一搜关键词：`{meta.get('product', '')} 侵权` / `{meta.get('product', '')} 专利` / `{meta.get('product', '')} TRO`"
        )
        lines.append("")

    lines.append(
        "> ⚠️ **免责与盲区提示**：免费官方库存在**专利申请至公开的审查盲区期（数月至 18 个月）**，且脚本不包含付费“以图搜全球外观专利”引擎；本报告用于上架前初筛，高投入/开私模产品仍建议结合官方外观图比对或专业知产律师核验。"
    )
    return "\n".join(lines)


def run_single_scan(
    product: str,
    country: str = "US",
    brand: str = "",
    assignee: str = "",
    aliases: Optional[List[str]] = None,
    keywords: str = "",
    listing: str = "",
    after_year: Optional[int] = None,
    listing_age_months: Optional[float] = None,
    fba_sellers: Optional[int] = None,
    zombie_suspected: bool = False,
    limit: int = 8,
    max_tm_terms: int = 8,
    include_utility: bool = True,
) -> Dict[str, Any]:
    t0 = time.monotonic()
    alias_list = [a.strip() for a in (aliases or []) if a and a.strip()]
    design_queries = [product.strip()] + [a for a in alias_list if a.lower() != product.strip().lower()]

    tm_terms: List[str] = []
    if brand:
        tm_terms.append(brand.strip())
    if keywords:
        for kw in keywords.split(","):
            kw = kw.strip()
            if kw and kw not in tm_terms:
                tm_terms.append(kw)
    if listing:
        for cand in extract_candidate_trademark_terms(listing, max_terms=max_tm_terms):
            if cand not in tm_terms:
                tm_terms.append(cand)
    if not tm_terms and product:
        tm_terms = extract_candidate_trademark_terms(product, max_terms=4)
    tm_terms = tm_terms[:max_tm_terms]

    tm_root = discover_uspto_tm_root() if tm_terms else USPTO_TM_FALLBACK_ROOT
    tm_results_map: Dict[str, Dict[str, Any]] = {}

    with ThreadPoolExecutor(max_workers=6) as ex:
        fut_design = ex.submit(
            search_patents_multi,
            queries=design_queries,
            country=country,
            patent_type="DESIGN",
            after_year=after_year,
            limit=limit,
        )
        fut_utility = (
            ex.submit(
                search_patents,
                query=product,
                country=country,
                patent_type="PATENT",
                after_year=after_year,
                limit=max(3, min(limit, 6)),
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
                limit=limit,
            )
            if assignee
            else None
        )
        fut_cr = ex.submit(search_us_copyright, product, max(3, min(limit, 8)))
        fut_tms = {
            ex.submit(
                search_uspto_trademarks,
                term=t,
                live_only=True,
                exact=True,
                limit=3,
                service_root=tm_root,
            ): t
            for t in tm_terms
        }

        design_patents = fut_design.result()
        utility_patents = fut_utility.result() if fut_utility else None
        assignee_patents = fut_assignee.result() if fut_assignee else None
        copyrights = fut_cr.result()
        for f, t in fut_tms.items():
            res = f.result()
            res["term"] = t
            tm_results_map[t] = res

    trademarks = [tm_results_map[t] for t in tm_terms if t in tm_results_map]
    links = build_verification_links(product, brand=brand or None, country=country)
    marketplace_signal = evaluate_marketplace_signals(
        listing_age_months=listing_age_months,
        fba_sellers=fba_sellers,
        zombie_suspected=zombie_suspected,
    )

    return {
        "meta": {
            "product": product,
            "country": country,
            "brand": brand,
            "assignee": assignee,
            "aliases": alias_list,
            "elapsed_sec": round(time.monotonic() - t0, 2),
        },
        "marketplace_signal": marketplace_signal,
        "design_patents": design_patents,
        "assignee_patents": assignee_patents,
        "utility_patents": utility_patents,
        "trademarks": trademarks,
        "copyrights": copyrights,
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
    if input_path and os.path.isfile(input_path):
        with open(input_path, "r", encoding="utf-8-sig") as fh:
            first_line = fh.readline()
            fh.seek(0)
            if "," in first_line and "product" in first_line.lower():
                reader = csv.DictReader(fh)
                for r in reader:
                    prod = (r.get("product") or "").strip()
                    if not prod:
                        continue
                    age_raw = (r.get("listing_age_months") or "").strip()
                    fba_raw = (r.get("fba_sellers") or "").strip()
                    rows.append(
                        {
                            "product": prod,
                            "country": (r.get("country") or default_country).strip() or default_country,
                            "brand": (r.get("brand") or "").strip(),
                            "assignee": (r.get("assignee") or "").strip(),
                            "aliases": [a.strip() for a in (r.get("aliases") or "").split(";") if a.strip()],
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
        "| 风险评级 | 产品 | 外观专利命中 | Live 商标命中 | 版权命中 | 核心风险线索 | 快速核验 |",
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
        quick = f"[外观]({links.get('google_patents_design', '')}) / [前台]({links.get('amazon_us_search', '')})"
        lines.append(
            f"| {badge.get(tier, tier)} | `{meta['product']}` | {dp_str} | {tm_hits} | {cr_str} | {rec['risk_reason']} | {quick} |"
        )
    lines.append("")
    lines.append(
        "> ⚠️ 批量初筛用于快速淘汰明显高危品；对拟重点开发的 `LOW`/`MEDIUM` 款，建议再用 `scan --aliases --assignee` 做深度复核并人工看外观图。"
    )
    return "\n".join(lines)


def cmd_scan(args: argparse.Namespace) -> Dict[str, Any]:
    aliases = [a.strip() for a in args.aliases.split(",") if a.strip()] if getattr(args, "aliases", "") else []
    return run_single_scan(
        product=args.product,
        country=args.country,
        brand=args.brand,
        assignee=args.assignee,
        aliases=aliases,
        keywords=args.keywords,
        listing=args.listing,
        after_year=args.after_year,
        listing_age_months=args.listing_age_months,
        fba_sellers=args.fba_sellers,
        zombie_suspected=args.zombie_suspected,
        limit=args.limit,
        max_tm_terms=args.max_tm_terms,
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
    p_scan.add_argument("--country", default="US", help="Target patent country (US, EP, DE, GB, JP, CN, ALL)")
    p_scan.add_argument("--brand", default="", help="Brand or competitor brand name to check in USPTO")
    p_scan.add_argument("--assignee", default="", help="Competitor company/inventor name for patent reverse lookup")
    p_scan.add_argument("--keywords", default="", help="Comma-separated extra trademark words to check")
    p_scan.add_argument("--listing", default="", help="Listing title/bullets text to auto-extract risky brand terms")
    p_scan.add_argument("--after-year", type=int, default=None, help="Filter patents with priority after YYYY")
    p_scan.add_argument("--listing-age-months", type=float, default=None, help="Earliest verified Amazon listing age in months")
    p_scan.add_argument("--fba-sellers", type=int, default=None, help="Count of distinct brands selling the same mold via FBA")
    p_scan.add_argument("--zombie-suspected", action="store_true", help="Flag if Date First Available is much older than first matching photo review")
    p_scan.add_argument("--limit", type=int, default=8, help="Max results per section")
    p_scan.add_argument("--max-tm-terms", type=int, default=8, help="Max trademark terms to query")
    p_scan.add_argument("--format", choices=["markdown", "json"], default="markdown")

    # batch
    p_batch = sub.add_parser("batch", help="Batch-screen multiple candidate products concurrently")
    p_batch.add_argument("--products", default="", help="Comma-separated English product names")
    p_batch.add_argument("--input", dest="input_path", default="", help="Path to CSV (with product header) or plain TXT file")
    p_batch.add_argument("--country", default="US", help="Default target patent country")
    p_batch.add_argument("--limit", type=int, default=5, help="Max results per product")
    p_batch.add_argument("--format", choices=["markdown", "json"], default="markdown")

    # trademark
    p_tm = sub.add_parser("trademark", help="Query USPTO Trademark Search (keyless)")
    p_tm.add_argument("--term", default="", help="Wordmark to check")
    p_tm.add_argument("--owner", default="", help="Owner/company name to reverse-lookup")
    p_tm.add_argument("--listing", default="", help="Auto-extract and batch-check terms from Listing text")
    p_tm.add_argument("--include-dead", action="store_true", help="Include dead/abandoned marks")
    p_tm.add_argument("--fuzzy", action="store_true", help="Use non-exact query match")
    p_tm.add_argument("--limit", type=int, default=10)
    p_tm.add_argument("--format", choices=["markdown", "json"], default="json")

    # patent
    p_pat = sub.add_parser("patent", help="Query Google Patents (keyless)")
    p_pat.add_argument("--query", default="", help="Product keywords")
    p_pat.add_argument("--assignee", default="", help="Assignee / company / inventor")
    p_pat.add_argument("--country", default="US", help="US, EP, DE, GB, JP, CN, ALL")
    p_pat.add_argument("--type", dest="patent_type", default="DESIGN", choices=["DESIGN", "PATENT", "ALL"])
    p_pat.add_argument("--after-year", type=int, default=None)
    p_pat.add_argument("--limit", type=int, default=10)
    p_pat.add_argument("--format", choices=["markdown", "json"], default="json")

    # copyright
    p_cr = sub.add_parser("copyright", help="Query US Copyright Office Public Records (keyless)")
    p_cr.add_argument("--query", required=True, help="Keywords / title / claimant")
    p_cr.add_argument("--limit", type=int, default=10)
    p_cr.add_argument("--format", choices=["markdown", "json"], default="json")

    args = parser.parse_args(argv)

    if args.command == "scan":
        out = cmd_scan(args)
        if args.format == "markdown":
            print(format_markdown_report(out))
        else:
            print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.command == "batch":
        t0 = time.monotonic()
        items = load_batch_items(args.products, args.input_path, default_country=args.country)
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
                    listing_age_months=it.get("listing_age_months"),
                    fba_sellers=it.get("fba_sellers"),
                    limit=args.limit,
                    max_tm_terms=3,
                    include_utility=False,
                )
                for it in items
            ]
            for f in as_completed(futs):
                scan_res = f.result()
                tier, score, reason = compute_overall_risk(scan_res)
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
            terms = extract_candidate_trademark_terms(args.listing, max_terms=12)
            out = []
            for t in terms:
                r = search_uspto_trademarks(
                    term=t,
                    live_only=not args.include_dead,
                    exact=not args.fuzzy,
                    limit=3,
                    service_root=tm_root,
                )
                r["term"] = t
                out.append(r)
        else:
            out = search_uspto_trademarks(
                term=args.term,
                owner=args.owner or None,
                live_only=not args.include_dead,
                exact=not args.fuzzy,
                limit=args.limit,
                service_root=tm_root,
            )
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.command == "patent":
        out = search_patents(
            query=args.query,
            country=args.country,
            patent_type=args.patent_type,
            assignee=args.assignee or None,
            after_year=args.after_year,
            limit=args.limit,
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.command == "copyright":
        out = search_us_copyright(query=args.query, limit=args.limit)
        print(json.dumps(out, ensure_ascii=False, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
