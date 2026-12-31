#!/usr/bin/env python3
"""Cross-platform read-only Chromium bookmarks/tabs/URL helper for bookmarks-to-notion.

Reads only Chromium-family Bookmarks JSON files or open tab metadata (never cookies,
passwords, or session files, and never modifies browser bookmarks), and extracts
clean Amazon / 1688 URLs.
"""

from __future__ import annotations

import argparse
import hashlib
import tempfile
from contextlib import contextmanager
import json
import os
import re
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

DEFAULT_CACHE_PATH = (
    Path.home() / ".config" / "agent-secrets" / "bookmarks-to-notion" / "sync-cache.json"
)

AMAZON_ASIN_RE = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?#]|$)", re.IGNORECASE)
AMAZON_HOST_RE = re.compile(r"(?:[a-z0-9-]+\.)*(amazon\.(?:com|ca|com\.mx|com\.br|co\.uk|de|fr|it|es|nl|pl|se|com\.be|ie|co\.jp|in|sg|com\.au|ae|sa|com\.tr|eg|co\.za))")
OFFER_1688_RE = re.compile(r"/offer/(\d+)(?:\.html)?/?", re.IGNORECASE)
URL_EXTRACT_RE = re.compile(r"""https?://[^\s<>"'，；。、《》]+""", re.IGNORECASE)

MACOS_APP_NAMES: dict[str, str] = {
    "chrome": "Google Chrome",
    "chrome-canary": "Google Chrome Canary",
    "edge": "Microsoft Edge",
    "chromium": "Chromium",
}

BROWSER_PROCESS_NAMES: dict[str, dict[str, list[str]]] = {
    "darwin": {
        "chrome": ["Google Chrome"],
        "chrome-canary": ["Google Chrome Canary"],
        "edge": ["Microsoft Edge"],
        "chromium": ["Chromium"],
    },
    "win32": {
        "chrome": ["chrome.exe"],
        "chrome-canary": ["chrome.exe"],
        "edge": ["msedge.exe"],
        "chromium": ["chrome.exe", "chromium.exe"],
    },
    "linux": {
        "chrome": ["chrome", "google-chrome"],
        "chrome-canary": ["chrome-canary"],
        "edge": ["msedge", "microsoft-edge"],
        "chromium": ["chromium", "chromium-browser"],
    },
}


def browser_user_data_roots(platform_name: str | None = None) -> dict[str, Path]:
    plat = platform_name or sys.platform
    home = Path.home()
    if plat == "darwin":
        base = home / "Library" / "Application Support"
        return {
            "chrome": base / "Google" / "Chrome",
            "chrome-canary": base / "Google" / "Chrome Canary",
            "edge": base / "Microsoft Edge",
            "chromium": base / "Chromium",
        }
    if plat == "win32":
        local_app_data = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        return {
            "chrome": local_app_data / "Google" / "Chrome" / "User Data",
            "chrome-canary": local_app_data / "Google" / "Chrome SxS" / "User Data",
            "edge": local_app_data / "Microsoft" / "Edge" / "User Data",
            "chromium": local_app_data / "Chromium" / "User Data",
        }
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config"))
    return {
        "chrome": config_home / "google-chrome",
        "chrome-canary": config_home / "google-chrome-canary",
        "edge": config_home / "microsoft-edge",
        "chromium": config_home / "chromium",
    }


def discover_bookmark_files(
    browser_filter: str | None = None,
    profile_filter: str | None = None,
) -> list[tuple[str, str, Path]]:
    results: list[tuple[str, str, Path]] = []
    for family, root in browser_user_data_roots().items():
        if browser_filter and family != browser_filter:
            continue
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir():
                continue
            if profile_filter and child.name != profile_filter:
                continue
            bm_file = child / "Bookmarks"
            if bm_file.is_file():
                results.append((family, child.name, bm_file))
    return results


def load_bookmarks_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def iter_folders(data: dict[str, Any]) -> list[dict[str, Any]]:
    folders: list[dict[str, Any]] = []
    if not isinstance(data, dict) or not isinstance(data.get("roots"), dict):
        raise ValueError("Invalid bookmark roots")
    roots = data["roots"]

    def children_of(node):
        children = node.get("children", []) if isinstance(node, dict) else None
        if not isinstance(children, list) or any(not isinstance(item, dict) for item in children):
            raise ValueError("Invalid bookmark children")
        return children

    def walk(node: dict[str, Any], parts: list[str], root_key: str) -> None:
        if node.get("type") != "folder":
            return
        name = str(node.get("name") or "")
        next_parts = parts + ([name] if name else [])
        children = children_of(node)
        url_count = sum(1 for item in children if item.get("type") == "url")
        folders.append(
            {
                "id": str(node.get("id") or ""),
                "root": root_key,
                "name": name,
                "path": "/".join(next_parts),
                "url_count": url_count,
                "node": node,
            }
        )
        for child in children:
            if isinstance(child, dict) and child.get("type") == "folder":
                walk(child, next_parts, root_key)

    for root_key, root_node in roots.items():
        for child in children_of(root_node):
            if child.get("type") == "folder":
                walk(child, [], root_key)
    return folders


def find_folder(data: dict[str, Any], query: str) -> dict[str, Any]:
    normalized = query.strip().strip("/")
    folders = iter_folders(data)
    by_id = [f for f in folders if normalized and f["id"] == normalized]
    if len(by_id) > 1:
        raise ValueError("Ambiguous folder ID")
    if by_id:
        return by_id[0]
    exact_path = [f for f in folders if f["path"] == normalized]
    if len(exact_path) == 1:
        return exact_path[0]
    if len(exact_path) > 1:
        raise ValueError(f"Multiple folders matched path '{normalized}': {[f['id'] for f in exact_path]}")

    by_name = [f for f in folders if f["name"] == normalized]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        paths = ", ".join(f["path"] for f in by_name)
        raise ValueError(f"Ambiguous folder name '{normalized}'; specify full path: {paths}")
    raise ValueError(f"Bookmark folder not found: '{normalized}'")


def clean_product_url(raw_url: str) -> dict[str, Any]:
    parsed = urlparse(raw_url)
    host = parsed.hostname if parsed.scheme in ("http", "https") and parsed.username is None else ""
    host = host or ""
    if marketplace := AMAZON_HOST_RE.fullmatch(host):
        match = AMAZON_ASIN_RE.search(parsed.path or "")
        if match:
            asin = match.group(1).upper()
            qs = parse_qs(parsed.query)
            kept: list[str] = []
            if qs.get("th") in (["1"], ["0"]):
                kept.append(f"th={qs['th'][0]}")
            if qs.get("psc") in (["1"], ["0"]):
                kept.append(f"psc={qs['psc'][0]}")
            suffix = ("?" + "&".join(kept)) if kept else ""
            return {
                "platform": "amazon",
                "marketplace": marketplace.group(1),
                "asin": asin,
                "offer_id": None,
                "clean_url": f"https://{host}/dp/{asin}{suffix}",
            }
    match_1688 = OFFER_1688_RE.fullmatch(parsed.path) if host == "detail.1688.com" else None
    if match_1688:
        offer_id = match_1688.group(1)
        return {
            "platform": "1688",
            "asin": None,
            "offer_id": offer_id,
            "clean_url": f"https://detail.1688.com/offer/{offer_id}.html",
        }
    return {
        "platform": "other",
        "asin": None,
        "offer_id": None,
        "clean_url": raw_url,
    }


def link_identity(raw_url: str) -> tuple[str, ...]:
    url = raw_url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Expected an absolute HTTP(S) link")

    product = clean_product_url(url)
    marketplace = AMAZON_HOST_RE.fullmatch(parsed.hostname)
    if marketplace and product["asin"]:
        return ("amazon", marketplace.group(1), product["asin"])
    if product["offer_id"]:
        return ("1688", product["offer_id"])
    return ("url", url)


def incoming_identity(item: dict[str, Any]) -> tuple[str, ...]:
    if not isinstance(item, dict):
        raise ValueError("Each incoming item must contain a URL")
    url = item.get("clean_url") or item.get("raw_url") or item.get("url")
    if not isinstance(url, str):
        raise ValueError("Each incoming item must contain a URL")
    identities = [link_identity(item[key]) for key in ("raw_url", "clean_url", "url") if item.get(key)]
    products = {identity for identity in identities if identity[0] != "url"}
    if len(products) > 1:
        raise ValueError("Conflicting incoming product links")
    return next(iter(products), link_identity(url))


def check_links(
    incoming: list[dict[str, Any]], existing: list[dict[str, str]]
) -> list[dict[str, Any]]:
    pages_by_link: dict[tuple[str, ...], dict[str, None]] = {}
    for record in existing:
        page = record.get("page_url")
        if not isinstance(page, str) or not page.strip() or re.search(r"\s", page):
            raise ValueError("Missing or invalid card address")
        link_identity(page)
        key = link_identity(record["url"])
        pages_by_link.setdefault(key, {})[record["page_url"]] = None

    inputs_by_link: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for item in incoming:
        inputs_by_link.setdefault(incoming_identity(item), []).append(item)

    return [
        {"inputs": inputs, "matched_pages": list(pages_by_link.get(key, {}))}
        for key, inputs in inputs_by_link.items()
    ]


# Only strip a trailing assessment at a clause boundary. Keep qualifiers such
# as use, fit, style and negation in the label for the product-page check.
ASSESSMENT = re.compile(
    r"[,;。|]\s*(?:这款|该款|这条|这个|都是|都)?\s*"
    r"(?:(?:数据|销量|评分|流量|竞争|客单价)(?:很|最|较|还|好|差|强|大|高|低|小|一般|不错|\d)"
    r"|优先找|优先观望|(?:仅|只)供?参考|不上这款|暂不上|先观望|不优先|非重点|不是重点)"
)
SEPARATE_CARD = re.compile(r"单独建卡|独立建卡|单独一张|单独放|不要合并|不合并|独立选品")
PRIORITY_TAG = re.compile(
    r"(?:^|(?<=[\s,;。:、|/]))(?:这款|这条|这个)?(?:优先考虑|优先做|优先|重点看|重点|主推)"
    r"(?:这款|这条|这个|款)?(?=$|[\s,;。:、|/!])"
    r"|【\s*(?:优先|重点|主推)款?\s*】|\[\s*(?:优先|重点|主推)款?\s*\]|\(\s*(?:优先|重点|主推)款?\s*\)"
)
REFERENCE_ONLY = re.compile(r"观望|(?:仅|只)供?参考|不上这款|暂不上|不优先|非重点|不是重点")


def source_label(value: str) -> str:
    """Remove standalone editorial tags, preserving style and fit details."""
    value = PRIORITY_TAG.sub(" ", value)
    value = ASSESSMENT.split(value, maxsplit=1)[0].strip(" \t\n,;。:、|/!")
    return " ".join(value.split()).casefold()


def card_candidates(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Suggest cards by source label within one database. Indices refer to check_links."""
    candidates = []
    by_label = {}
    suppliers = []
    priority_indices = set()
    priority_products = set()
    for index, group in enumerate(groups):
        if group["matched_pages"]:
            continue
        records = group["inputs"]
        identity = incoming_identity(records[0])
        labels = set()
        separate = False
        priority = False
        reference_only = False
        for record in records:
            title = unicodedata.normalize("NFKC", str(record.get("name") or record.get("title") or ""))
            note = unicodedata.normalize("NFKC", str(record.get("note") or ""))
            annotations = f"{title} {note}"
            if SEPARATE_CARD.search(annotations):
                separate = True
            if PRIORITY_TAG.search(annotations):
                priority = True
            if REFERENCE_ONLY.search(annotations):
                reference_only = True
            label = source_label(title) or source_label(note)
            if label:
                labels.add(label)
        if priority and not reference_only:
            priority_indices.add(index)
            if identity[0] == "amazon":
                priority_products.add(index)
        label = next(iter(labels)) if len(labels) == 1 else ""
        entry = {"label": label, "members": [index]}
        if separate or not label or identity[0] == "url":
            entry["reason"] = "separate" if separate else "review"
            candidates.append(entry)
        elif identity[0] == "1688":
            suppliers.append(entry)
        else:
            market = identity[1]
            markets = by_label.setdefault(label, {})
            if market in markets:
                markets[market]["members"].append(index)
            else:
                entry["marketplace"] = market
                markets[market] = entry
                candidates.append(entry)

    # Resolve offers after all Amazon records, even when the offer came first.
    for supplier in suppliers:
        markets = by_label.get(supplier["label"], {})
        if len(markets) == 1:
            target = next(iter(markets.values()))
            target["members"].extend(supplier["members"])
        else:
            supplier["reason"] = "review_supply"
            candidates.append(supplier)
    # Keep the card order independent of which product is promoted within it.
    candidates.sort(key=lambda entry: min(entry["members"]))
    for entry in candidates:
        members = entry["members"]
        members.sort(key=lambda index: (index not in priority_indices, index))
        entry["priority_members"] = [index for index in members if index in priority_indices]
        compare_styles = [index for index in entry["priority_members"] if index in priority_products]
        if len(compare_styles) > 1:
            entry["compare_styles"] = compare_styles
    return candidates


def is_browser_running(browser_family: str) -> bool:
    plat = "darwin" if sys.platform == "darwin" else ("win32" if sys.platform == "win32" else "linux")
    names = BROWSER_PROCESS_NAMES.get(plat, {}).get(browser_family, [])
    if not names:
        return False
    try:
        if plat == "win32":
            proc = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            lowered = proc.stdout.lower()
            return any(f'"{name.lower()}"' in lowered for name in names)
        for name in names:
            proc = subprocess.run(
                ["pgrep", "-x", name],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return True
    except OSError:
        return False
    return False


def resolve_single_bookmarks_file(
    browser: str | None,
    profile: str | None,
    bookmarks_file: str | None,
) -> tuple[str, str, Path]:
    if bookmarks_file:
        path = Path(bookmarks_file).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Bookmarks file not found: {path}")
        if browser or profile:
            for family, directory, candidate in discover_bookmark_files(browser, profile):
                if candidate.resolve() == path:
                    return family, directory, path
            raise ValueError("Bookmarks file does not match selected browser/profile")
        return ("custom", path.parent.name, path)
    matches = discover_bookmark_files(browser_filter=browser, profile_filter=profile)
    if not matches:
        raise FileNotFoundError(
            f"No Chromium Bookmarks file found for browser={browser or '*'} profile={profile or '*'}"
        )
    if len(matches) > 1:
        options = ", ".join(f"{fam}:{prof}" for fam, prof, _ in matches)
        raise ValueError(f"Multiple profiles found ({options}); specify --browser and --profile")
    return matches[0]


def cmd_list_folders(args: argparse.Namespace) -> int:
    files = discover_bookmark_files(browser_filter=args.browser, profile_filter=args.profile)
    output: list[dict[str, Any]] = []
    for family, profile, path in files:
        try:
            data = load_bookmarks_json(path)
            folders_read = iter_folders(data)
        except (OSError, ValueError, RecursionError) as exc:
            output.append({"browser": family, "profile": profile, "error": str(exc)})
            continue
        folders = [
            {
                "id": f["id"],
                "path": f["path"],
                "url_count": f["url_count"],
            }
            for f in folders_read
            if (not args.non_empty) or f["url_count"] > 0
        ]
        output.append(
            {
                "browser": family,
                "profile": profile,
                "folder_count": len(folders),
                "folders": folders,
            }
        )
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    family, profile, path = resolve_single_bookmarks_file(
        args.browser, args.profile, args.bookmarks_file
    )
    data = load_bookmarks_json(path)
    folder = find_folder(data, args.folder)
    items: list[dict[str, Any]] = []
    for child in folder["node"].get("children") or []:
        if not isinstance(child, dict) or child.get("type") != "url":
            continue
        raw_url = str(child.get("url") or "")
        parsed = clean_product_url(raw_url)
        items.append(
            {
                "id": str(child.get("id") or ""),
                "name": str(child.get("name") or ""),
                "marketplace": parsed.get("marketplace"),
                "platform": parsed["platform"],
                "asin": parsed["asin"],
                "offer_id": parsed["offer_id"],
                "clean_url": parsed["clean_url"],
                "raw_url": raw_url,
            }
        )
    payload = {
        "browser": family,
        "profile": profile,
        "folder_id": folder["id"],
        "folder_path": folder["path"],
        "count": len(items),
        "items": items,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def parse_url_inputs(raw_inputs: list[str], only_products: bool = False, dedupe: bool = False) -> list[dict[str, Any]]:
    urls: list[str] = []
    for chunk in raw_inputs:
        found = URL_EXTRACT_RE.findall(re.sub(r"[,;](?=https?://)", " ", chunk, flags=re.I))
        if found:
            urls.extend(found)
        elif chunk.strip().startswith(("http://", "https://")):
            urls.append(chunk.strip())

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_url in urls:
        cleaned_raw = raw_url.rstrip(".,;:!?，。；：！？")
        parsed = clean_product_url(cleaned_raw)
        if only_products and parsed["platform"] not in ("amazon", "1688"):
            continue
        if dedupe and parsed["clean_url"] in seen:
            continue
        seen.add(parsed["clean_url"])
        items.append(
            {
                "marketplace": parsed.get("marketplace"),
                "platform": parsed["platform"],
                "asin": parsed["asin"],
                "offer_id": parsed["offer_id"],
                "clean_url": parsed["clean_url"],
                "raw_url": cleaned_raw,
            }
        )
    return items


def filter_tab_records(
    records: list[dict[str, Any]],
    only_products: bool = False,
    dedupe: bool = False,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rec in records:
        raw_url = str(rec.get("url") or "")
        parsed = clean_product_url(raw_url)
        if only_products and parsed["platform"] not in ("amazon", "1688"):
            continue
        if dedupe and parsed["clean_url"] in seen:
            continue
        seen.add(parsed["clean_url"])
        items.append(
            {
                "window_index": rec.get("window_index"),
                "tab_index": rec.get("tab_index"),
                "title": str(rec.get("title") or ""),
                "marketplace": parsed.get("marketplace"),
                "platform": parsed["platform"],
                "asin": parsed["asin"],
                "offer_id": parsed["offer_id"],
                "clean_url": parsed["clean_url"],
                "raw_url": raw_url,
            }
        )
    return items


def read_macos_browser_tabs(browser_family: str) -> list[dict[str, Any]]:
    app_name = MACOS_APP_NAMES.get(browser_family)
    if not app_name:
        raise ValueError(f"Unsupported browser for tab listing: {browser_family}")
    if not is_browser_running(browser_family):
        return []
    script = f"""
    const windows = Application({json.dumps(app_name)}).windows();
    const rows = [];
    windows.forEach((win, wi) => win.tabs().forEach((tab, ti) =>
      rows.push({{window_index: wi+1, tab_index: ti+1, url: tab.url(), title: tab.title()}})));
    JSON.stringify(rows);
    """
    proc = subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"Failed to inspect open tabs in {app_name}")
    records = json.loads(proc.stdout)
    if not isinstance(records, list) or not all(isinstance(r, dict) and isinstance(r.get("url"), str) for r in records):
        raise ValueError("Malformed browser tab data")
    return records


def cmd_list_tabs(args: argparse.Namespace) -> int:
    browser_family = args.browser or "chrome"
    if sys.platform != "darwin":
        print(
            json.dumps(
                {
                    "status": "unsupported_os",
                    "platform": sys.platform,
                    "browser": browser_family,
                    "message": (
                        "Direct OS-level open-tab enumeration is currently implemented for macOS only. "
                        "Use your connected browser tool or pass copied URLs to `parse-urls`."
                    ),
                    "items": [],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if not args.all_profiles:
        raise ValueError("无法按 Profile 隔离窗口。请使用指定书签文件夹或粘贴链接。")
    records = read_macos_browser_tabs(browser_family)
    items = filter_tab_records(records, only_products=args.only_products, dedupe=args.dedupe)
    print(
        json.dumps(
            {
                "status": "ok",
                "browser": browser_family,
                "total_open_tabs": len(records),
                "count": len(items),
                "items": items,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_parse_urls(args: argparse.Namespace) -> int:
    raw_inputs = list(args.urls or [])
    if args.stdin or not raw_inputs:
        raw_inputs.append(sys.stdin.read())
    items = parse_url_inputs(raw_inputs, only_products=args.only_products, dedupe=args.dedupe)
    print(
        json.dumps(
            {
                "count": len(items),
                "items": items,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_check_links(args: argparse.Namespace) -> int:
    # Escaped JSON also works when a Windows terminal uses a non-UTF-8 code page.
    data = json.loads(sys.stdin.buffer.read())
    groups = check_links(data["incoming"], data["existing"])
    result = {"groups": groups}
    if args.plan:
        result["candidates"] = card_candidates(groups)
        # Preserve source order in groups. Only schedule unmatched Amazon items.
        queues = {}
        for card in result["candidates"]:
            for index in card["members"]:
                identity = incoming_identity(groups[index]["inputs"][0])
                if identity[0] == "amazon":
                    _, site, asin = identity
                    queues.setdefault(site, []).append({"index": index, "asin": asin})
        result["amazon"] = queues
    print(json.dumps(result))
    return 0


def resolve_cache_path(cache_file: str | None) -> Path:
    if cache_file:
        return Path(cache_file).expanduser().absolute()
    return DEFAULT_CACHE_PATH


def load_sync_cache(path: Path, *, warnings: list[str] | None = None) -> dict[str, Any]:
    if path.is_symlink():
        raise ValueError("Refusing symbolic link cache")
    if not path.is_file():
        return {"version": 1, "databases": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or type(data.get("version", 1)) is not int
            or data.get("version", 1) != 1 or not isinstance(data.get("databases"), dict)):
        raise ValueError("Unsupported cache schema. Preserve the file and rebuild from Notion.")
    for name, db in list(data["databases"].items()):
        if not isinstance(db, dict) or not isinstance(db.get("cards"), dict):
            if warnings is None:
                raise ValueError("Invalid database cache. Preserve it and rebuild from Notion.")
            warnings.append("Invalid database cache ignored. Rebuild from Notion before updating.")
            del data["databases"][name]
            continue
        for key, card in list(db["cards"].items()):
            if (not key.strip() or not isinstance(card, dict) or not isinstance(card.get("links"), list)
                    or not isinstance(card.get("last_edited", ""), str)):
                if warnings is None:
                    raise ValueError("Invalid card cache. Preserve it and rebuild from Notion.")
                warnings.append("Invalid card cache ignored. Read the card again before rebuilding.")
                del db["cards"][key]
    data["version"] = 1
    return data


def save_sync_cache(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def cache_revision(entry):
    return hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()


def page_address(row):
    if not isinstance(row, dict):
        raise ValueError("Invalid card row")
    page = row.get("page_url") or row.get("url")
    if not isinstance(page, str) or not page.strip():
        raise ValueError("Missing card address; partial input cannot be used for pruning")
    return page.strip()


def normalize_cached_links(raw_links: list[str]) -> list[str]:
    seen: dict[tuple[str, ...], str] = {}
    if not isinstance(raw_links, list):
        raise ValueError("links must be an array")
    for raw in raw_links:
        if not isinstance(raw, str):
            raise ValueError("links must be strings")
        url = raw.strip()
        key = link_identity(url)
        cleaned = clean_product_url(url)["clean_url"]
        seen.setdefault(key, cleaned)
    return list(seen.values())


def cache_diff(
    cache_data: dict[str, Any],
    database_id: str,
    rows: list[dict[str, Any]],
    incoming: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Filter only unchanged links. Never filter pages requiring a refresh or prune."""
    wanted = None if incoming is None else {incoming_identity(item) for item in incoming}
    db_entry = cache_data.get("databases", {}).get(database_id, {})
    cached_cards: dict[str, dict[str, Any]] = db_entry.get("cards") or {}

    stale_pages: list[dict[str, Any]] = []
    cached_existing: list[dict[str, str]] = []
    unchanged_count = 0
    seen_page_urls: set[str] = set()

    unique = {}
    for row in rows:
        page_url = page_address(row)
        if page_url in unique and unique[page_url].get("last_edited") != row.get("last_edited"):
            unique[page_url] = dict(row, last_edited="")
        else:
            unique[page_url] = row
    for page_url, row in unique.items():
        seen_page_urls.add(page_url)
        last_edited = str(row.get("last_edited") or "").strip()
        cached = cached_cards.get(page_url)
        if (
            isinstance(cached, dict)
            and last_edited
            and str(cached.get("last_edited") or "").strip() == last_edited
            and isinstance(cached.get("links"), list)
        ):
            try:
                matches = [link for link in normalize_cached_links(cached["links"]) if wanted is None or link_identity(link) in wanted]
            except (AttributeError, TypeError, ValueError):
                # An unreadable link makes the whole card unverified.
                pass
            else:
                unchanged_count += 1
                cached_existing.extend({"url": link, "page_url": page_url} for link in matches)
                continue
        stale_pages.append({"page_url": page_url, "title": str(row.get("title") or ""), "last_edited": last_edited})

    removed_pages = [url for url in cached_cards if url not in seen_page_urls]
    return {
        "database_id": database_id,
        "base_revision": cache_revision(db_entry),
        "total_rows": len(seen_page_urls),
        "unchanged_count": unchanged_count,
        "stale_count": len(stale_pages),
        "stale_pages": stale_pages,
        "removed_pages": removed_pages,
        "cached_existing": cached_existing,
    }


def cache_update(
    cache_data: dict[str, Any],
    database_id: str,
    cards: list[dict[str, Any]],
    prune_pages: list[str] | None = None,
    base_revision: str | None = None,
) -> dict[str, Any]:
    databases = cache_data.setdefault("databases", {})
    current = databases.get(database_id, {})
    if base_revision is not None and base_revision != cache_revision(current):
        raise ValueError("Cache changed. Run cache-diff again.")
    if prune_pages and not base_revision:
        raise ValueError("Pruning requires base_revision from cache-diff")
    if base_revision is None and any(page_address(c) in current.get("cards", {}) for c in cards):
        raise ValueError("Replacing cached cards requires base_revision")
    db_entry = databases.setdefault(database_id, {"updated_at": "", "cards": {}})
    stored_cards = db_entry.setdefault("cards", {})

    updated = 0
    stale = []
    for card in cards:
        page_url = page_address(card)
        try:
            links = normalize_cached_links(card.get("links"))
        except ValueError:
            stored_cards.pop(page_url, None)
            stale.append(page_url)
            continue
        stored_cards[page_url] = {
            "title": str(card.get("title") or ""),
            "last_edited": str(card.get("last_edited") or ""),
            "links": links,
        }
        updated += 1

    pruned = 0
    for page_url in prune_pages or []:
        if page_url in stored_cards:
            del stored_cards[page_url]
            pruned += 1

    db_entry["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "database_id": database_id,
        "updated_cards": updated,
        "stale_pages": stale,
        "pruned_cards": pruned,
        "total_cached_cards": len(stored_cards),
    }


def cmd_cache_diff(args: argparse.Namespace) -> int:
    data = json.loads(sys.stdin.buffer.read())
    path = resolve_cache_path(args.cache_file)
    warnings = []
    cache_data = load_sync_cache(path, warnings=warnings)
    incoming = None
    if "incoming" in data and not args.full:
        incoming = data["incoming"]
        if not isinstance(incoming, list):
            raise ValueError("incoming must be an array")
    if not isinstance(data.get("rows"), list):
        raise ValueError("cache-diff requires a complete rows array")
    result = cache_diff(cache_data, str(data["database_id"]), data["rows"], incoming)
    if incoming is not None:
        result["filtered"] = True
    if warnings:
        result["cache_warnings"] = sorted(set(warnings))
        result["rebuild_required"] = True
        result.pop("base_revision", None)
    result["cache_exists"] = path.is_file()
    print(json.dumps(result, ensure_ascii=False))
    return 0


@contextmanager
def cache_lock(path: Path):
    """Lock a stable sibling: the cache inode changes on every replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".lock")
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "r+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        # Closing the handle releases the lock, including on exceptions.
        yield


def cmd_cache_update(args: argparse.Namespace) -> int:
    data = json.loads(sys.stdin.buffer.read())
    path = resolve_cache_path(args.cache_file)
    with cache_lock(path):
        cache_data = load_sync_cache(path)
        summary = cache_update(
            cache_data,
            str(data["database_id"]),
            list(data.get("cards") or []),
            list(data.get("prune_pages") or []),
            data.get("base_revision"),
        )
        save_sync_cache(path, cache_data)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Cross-platform Chromium bookmarks helper.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list-folders", help="List Chromium browser profiles and bookmark folders.")
    p_list.add_argument("--browser", choices=["chrome", "chrome-canary", "edge", "chromium"])
    p_list.add_argument("--profile")
    p_list.add_argument("--non-empty", action="store_true", help="Only show folders containing URLs.")
    p_list.set_defaults(func=cmd_list_folders)

    p_export = sub.add_parser("export", help="Export bookmarks from a folder with cleaned URLs.")
    p_export.add_argument("--browser", choices=["chrome", "chrome-canary", "edge", "chromium"])
    p_export.add_argument("--profile")
    p_export.add_argument("--folder", required=True, help="Folder path (A/B), unique leaf name, or folder ID.")
    p_export.add_argument("--bookmarks-file", help="Explicit Bookmarks JSON path (optional).")
    p_export.set_defaults(func=cmd_export)

    p_tabs = sub.add_parser("list-tabs", help="Read-only list of open browser tabs (macOS native).")
    p_tabs.add_argument("--browser", choices=["chrome", "chrome-canary", "edge", "chromium"], default="chrome")
    p_tabs.add_argument("--all-profiles", action="store_true",
                        help="Only with explicit permission to read all windows of this browser.")
    p_tabs.add_argument("--only-products", action="store_true", help="Keep only Amazon and 1688 URLs.")
    p_tabs.add_argument("--dedupe", action="store_true", help="Deduplicate by cleaned URL.")
    p_tabs.set_defaults(func=cmd_list_tabs)

    p_parse = sub.add_parser("parse-urls", help="Parse and clean directly provided product URLs.")
    p_parse.add_argument("urls", nargs="*", help="URLs or text containing URLs.")
    p_parse.add_argument("--stdin", action="store_true", help="Read URLs from standard input.")
    p_parse.add_argument("--only-products", action="store_true", help="Keep only Amazon and 1688 URLs.")
    p_parse.add_argument("--dedupe", action="store_true", help="Deduplicate by cleaned URL.")
    p_parse.set_defaults(func=cmd_parse_urls)

    p_check = sub.add_parser("check-links", help="Group incoming links and match supplied Notion links from JSON stdin.")
    p_check.add_argument("--plan", action="store_true", help="Suggest cards for unmatched links in one database.")
    p_check.set_defaults(func=cmd_check_links)

    p_cdiff = sub.add_parser(
        "cache-diff",
        help="Compare Notion database rows against local sync cache to return stale pages and cached links.",
    )
    p_cdiff.add_argument("--cache-file", help="Explicit cache JSON path (defaults to local secrets directory).")
    p_cdiff.add_argument("--full", action="store_true", help="Return all cached links even with incoming in stdin.")
    p_cdiff.set_defaults(func=cmd_cache_diff)

    p_cupdate = sub.add_parser(
        "cache-update",
        help="Upsert verified Notion card links into local sync cache and prune deleted pages.",
    )
    p_cupdate.add_argument("--cache-file", help="Explicit cache JSON path (defaults to local secrets directory).")
    p_cupdate.set_defaults(func=cmd_cache_update)

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
