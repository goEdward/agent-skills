#!/usr/bin/env python3
"""Cross-platform Chromium bookmarks helper for bookmarks-to-notion.

Reads only Chromium-family Bookmarks JSON files (never cookies, passwords, or
session files), extracts clean Amazon / 1688 URLs, and safely moves bookmarks
when the target browser process is not running.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

AMAZON_ASIN_RE = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?#]|$)", re.IGNORECASE)
OFFER_1688_RE = re.compile(r"detail\.1688\.com/offer/(\d+)\.html", re.IGNORECASE)
URL_EXTRACT_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#@!$&'*+,;=%]+", re.IGNORECASE)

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
    roots = data.get("roots", {})

    def walk(node: dict[str, Any], parts: list[str], root_key: str) -> None:
        if node.get("type") != "folder":
            return
        name = str(node.get("name") or "")
        next_parts = parts + ([name] if name else [])
        children = node.get("children") or []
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
        if isinstance(root_node, dict):
            for child in root_node.get("children") or []:
                if isinstance(child, dict) and child.get("type") == "folder":
                    walk(child, [], root_key)
    return folders


def find_folder(data: dict[str, Any], query: str) -> dict[str, Any]:
    normalized = query.strip().strip("/")
    folders = iter_folders(data)
    exact_path = [f for f in folders if f["path"] == normalized]
    if len(exact_path) == 1:
        return exact_path[0]
    if len(exact_path) > 1:
        raise ValueError(f"Multiple folders matched path '{normalized}': {[f['id'] for f in exact_path]}")

    by_id = [f for f in folders if f["id"] == normalized]
    if len(by_id) == 1:
        return by_id[0]

    by_name = [f for f in folders if f["name"] == normalized]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        paths = ", ".join(f["path"] for f in by_name)
        raise ValueError(f"Ambiguous folder name '{normalized}'; specify full path: {paths}")
    raise ValueError(f"Bookmark folder not found: '{normalized}'")


def clean_product_url(raw_url: str) -> dict[str, Any]:
    parsed = urlparse(raw_url)
    host = (parsed.netloc or "").lower()
    if "amazon." in host:
        match = AMAZON_ASIN_RE.search(parsed.path or "")
        if match:
            asin = match.group(1).upper()
            qs = parse_qs(parsed.query)
            kept: list[str] = []
            if "th" in qs and qs["th"]:
                kept.append(f"th={qs['th'][0]}")
            if "psc" in qs and qs["psc"]:
                kept.append(f"psc={qs['psc'][0]}")
            suffix = ("?" + "&".join(kept)) if kept else ""
            return {
                "platform": "amazon",
                "asin": asin,
                "offer_id": None,
                "clean_url": f"https://{host}/dp/{asin}{suffix}",
            }
    match_1688 = OFFER_1688_RE.search(raw_url)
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


def compute_chromium_checksum(data: dict[str, Any]) -> str:
    """Compute Chromium's bookmark MD5 checksum across roots."""
    md5 = hashlib.md5()

    def update_node(node: dict[str, Any]) -> None:
        md5.update(str(node.get("id", "")).encode("utf-8"))
        md5.update(str(node.get("name", "")).encode("utf-16-le"))
        node_type = node.get("type")
        if node_type == "url":
            md5.update(b"url")
            md5.update(str(node.get("url", "")).encode("utf-8"))
        elif node_type == "folder":
            md5.update(b"folder")
            for child in node.get("children") or []:
                if isinstance(child, dict):
                    update_node(child)

    roots = data.get("roots", {})
    for key in ("bookmark_bar", "other", "synced"):
        node = roots.get(key)
        if isinstance(node, dict):
            update_node(node)
    return md5.hexdigest()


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
        return (browser or "custom", profile or path.parent.name, path)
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
        except Exception as exc:
            output.append({"browser": family, "profile": profile, "error": str(exc)})
            continue
        folders = [
            {
                "id": f["id"],
                "path": f["path"],
                "url_count": f["url_count"],
            }
            for f in iter_folders(data)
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


def cmd_move(args: argparse.Namespace) -> int:
    family, profile, path = resolve_single_bookmarks_file(
        args.browser, args.profile, args.bookmarks_file
    )
    if not args.bookmarks_file and not args.force and is_browser_running(family):
        shortcut = "Cmd+Option+B" if sys.platform == "darwin" else "Ctrl+Shift+O"
        msg = {
            "status": "blocked_browser_running",
            "browser": family,
            "profile": profile,
            "message": (
                f"Target browser ({family}) is currently running; refusing to overwrite Bookmarks file "
                f"while live in memory. Either drag bookmarks in Bookmark Manager ({shortcut}) "
                f"or quit {family} completely and re-run move."
            ),
        }
        print(json.dumps(msg, ensure_ascii=False, indent=2))
        return 2

    data = load_bookmarks_json(path)
    src = find_folder(data, args.from_folder)
    dst = find_folder(data, args.to_folder)
    if src["id"] == dst["id"]:
        raise ValueError("Source and destination folders must be different")

    target_ids: set[str] | None = None
    if args.ids:
        target_ids = {item.strip() for item in args.ids.split(",") if item.strip()}
    elif not args.all:
        raise ValueError("Specify --ids <id1,id2,...> or --all")

    src_children: list[dict[str, Any]] = src["node"].get("children") or []
    dst_children: list[dict[str, Any]] = dst["node"].setdefault("children", [])

    moved: list[dict[str, Any]] = []
    remaining: list[dict[str, Any]] = []
    for child in src_children:
        cid = str(child.get("id") or "")
        is_match = child.get("type") == "url" and (target_ids is None or cid in target_ids)
        if is_match:
            moved.append(child)
        else:
            remaining.append(child)

    if not moved:
        print(json.dumps({"status": "noop", "moved_count": 0}, ensure_ascii=False, indent=2))
        return 0

    backup_path = path.with_name(f"{path.name}.bak.{int(time.time())}")
    shutil.copy2(path, backup_path)

    src["node"]["children"] = remaining
    dst_children.extend(moved)
    data["checksum"] = compute_chromium_checksum(data)

    tmp_path = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=3)
        fh.write("\n")
    os.replace(tmp_path, path)

    print(
        json.dumps(
            {
                "status": "moved",
                "browser": family,
                "profile": profile,
                "from_folder": src["path"],
                "to_folder": dst["path"],
                "moved_count": len(moved),
                "moved_ids": [str(item.get("id") or "") for item in moved],
                "remaining_in_source": len(remaining),
                "backup_file": str(backup_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def parse_url_inputs(raw_inputs: list[str], only_products: bool = False, dedupe: bool = False) -> list[dict[str, Any]]:
    urls: list[str] = []
    for chunk in raw_inputs:
        found = URL_EXTRACT_RE.findall(chunk)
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
    script = (
        f'tell application "{app_name}"\n'
        'set outLines to {}\n'
        'set wIdx to 0\n'
        'repeat with w in windows\n'
        '  set wIdx to wIdx + 1\n'
        '  set tIdx to 0\n'
        '  repeat with t in tabs of w\n'
        '    set tIdx to tIdx + 1\n'
        '    set end of outLines to (wIdx as string) & tab & (tIdx as string) & tab & (URL of t) & tab & (title of t)\n'
        '  end repeat\n'
        'end repeat\n'
        'set AppleScript\'s text item delimiters to linefeed\n'
        'return outLines as string\n'
        'end tell'
    )
    proc = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"Failed to inspect open tabs in {app_name}")
    records: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 3)
        if len(parts) < 3:
            continue
        w_idx, t_idx, url = parts[0], parts[1], parts[2]
        title = parts[3] if len(parts) > 3 else ""
        records.append(
            {
                "window_index": int(w_idx) if w_idx.isdigit() else w_idx,
                "tab_index": int(t_idx) if t_idx.isdigit() else t_idx,
                "url": url,
                "title": title,
            }
        )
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

    p_move = sub.add_parser("move", help="Move bookmarks between folders when browser is closed.")
    p_move.add_argument("--browser", choices=["chrome", "chrome-canary", "edge", "chromium"])
    p_move.add_argument("--profile")
    p_move.add_argument("--from-folder", required=True)
    p_move.add_argument("--to-folder", required=True)
    p_move.add_argument("--ids", help="Comma-separated bookmark IDs to move.")
    p_move.add_argument("--all", action="store_true", help="Move all URL bookmarks in source folder.")
    p_move.add_argument("--bookmarks-file", help="Explicit Bookmarks JSON path (optional).")
    p_move.add_argument("--force", action="store_true", help="Bypass running browser safety check.")
    p_move.set_defaults(func=cmd_move)

    p_tabs = sub.add_parser("list-tabs", help="Read-only list of open browser tabs (macOS native).")
    p_tabs.add_argument("--browser", choices=["chrome", "chrome-canary", "edge", "chromium"], default="chrome")
    p_tabs.add_argument("--only-products", action="store_true", help="Keep only Amazon and 1688 URLs.")
    p_tabs.add_argument("--dedupe", action="store_true", help="Deduplicate by cleaned URL.")
    p_tabs.set_defaults(func=cmd_list_tabs)

    p_parse = sub.add_parser("parse-urls", help="Parse and clean directly provided product URLs.")
    p_parse.add_argument("urls", nargs="*", help="URLs or text containing URLs.")
    p_parse.add_argument("--stdin", action="store_true", help="Read URLs from standard input.")
    p_parse.add_argument("--only-products", action="store_true", help="Keep only Amazon and 1688 URLs.")
    p_parse.add_argument("--dedupe", action="store_true", help="Deduplicate by cleaned URL.")
    p_parse.set_defaults(func=cmd_parse_urls)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
