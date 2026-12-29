"""Private, offline handoff from the host's public browser to the SKU scanner."""

import re
import shutil
from urllib.parse import urlsplit

from project import picture, read, require, save, scan, sha

SITES = {
    "com",
    "ca",
    "com.mx",
    "com.br",
    "co.uk",
    "de",
    "fr",
    "it",
    "es",
    "nl",
    "com.be",
    "ie",
    "se",
    "pl",
    "co.jp",
    "com.au",
    "in",
    "sg",
    "ae",
    "sa",
    "com.tr",
    "eg",
    "co.za",
}


def canonical(url):
    if re.fullmatch(r"[A-Za-z0-9]{10}", url):
        url = "https://www.amazon.com/dp/" + url
    u = urlsplit(url)
    host = (u.hostname or "").removeprefix("www.")
    require(
        u.scheme == "https"
        and u.username is None
        and u.port in (None, 443)
        and host in {"amazon." + t for t in SITES},
        "expected a public Amazon product URL",
    )
    m = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Za-z0-9]{10})(?:/|$)", u.path)
    require(m, "resolve short links in the browser first")
    return f"https://www.{host}/dp/{m[1].upper()}"


def links(root, urls):
    root = root.resolve()
    path = root / "analysis/browser_sources.json"
    data = read(path) if path.exists() else {}
    for url in urls:
        clean = canonical(url)
        data.setdefault(clean, {"status": "pending", "assets": []})
    save(path, data)
    for url in dict.fromkeys(map(canonical, urls)):
        for group in ("listing", "aplus", "brand"):
            folder = root / "incoming" / url.rsplit("/", 1)[1] / group
            require(folder.resolve() == folder.absolute(), "linked capture directory")
            folder.mkdir(parents=True, exist_ok=True)
    return list(dict.fromkeys(map(canonical, urls)))


def cache_status(root, urls):
    data = read(root / "analysis/browser_sources.json")
    result = {}
    for url in urls:
        entry = data[url]
        rows = entry["assets"]
        valid = entry["status"] == "ok" and bool(rows)
        for row in rows:
            key = row["asset"]
            if not re.fullmatch(
                r"competitor_refs/[a-f0-9]{64}\.(jpg|jpeg|webp|png)", key
            ):
                valid = False
                break
            file = root / "input" / key
            if not file.is_file() or file.is_symlink() or sha(file) != row["sha256"]:
                valid = False
                break
        result[url] = {
            "verified_files": len(rows) if valid else 0,
            "status": entry["status"],
        }
    return result


def ingest(root):
    """Only accept files already observed and saved by the host browser."""
    root = root.resolve()
    path = root / "analysis/browser_sources.json"
    data = read(path)
    incoming = root / "incoming"
    dest = root / "input/competitor_refs"
    seen = {sha(p): p for p in sorted(dest.iterdir()) if p.is_file()}
    skipped, added = [], []
    for page in read(incoming / "pages.json"):
        url = canonical(page["url"])
        entry = data[url]
        if page["status"] in ("blocked", "unavailable", "partial") and not page.get(
            "assets"
        ):
            entry["status"] = page["status"]
            continue
        require(page["status"] in ("ok", "partial"), "invalid capture status")
        require(page.get("assets"), "empty capture")
        if canonical(page["current"]) != url or page.get("variant_checked") is not True:
            entry["status"] = "check_variant"
            continue
        entry["status"] = page["status"]
        if page["status"] == "ok":
            entry["assets"] = []
        for row in page["assets"]:
            section, name = row["section"], row["file"]
            if (
                section not in ("main", "gallery", "basic", "premium", "brand", "aplus")
                or row.get("selected") is not True
            ):
                skipped.append(section)
                continue
            group = {"main": "listing", "gallery": "listing", "brand": "brand"}.get(
                section, "aplus"
            )
            prefix = url.rsplit("/", 1)[1] + "/" + group + "/"
            filename = name.removeprefix(prefix)
            require(
                re.fullmatch(
                    r"[A-Za-z0-9_-]+\.(?:jpg|jpeg|webp|png)", filename, re.IGNORECASE
                ),
                "invalid capture name",
            )
            source = incoming / name
            require(
                source.is_file()
                and source.absolute() == source.resolve()
                and source.stat().st_nlink == 1,
                "missing browser capture",
            )
            code = sha(source)
            if code not in seen:
                im = picture(source)
                if min(im.size) < 100:
                    skipped.append("thumbnail")
                    continue
                target = dest / (code + source.suffix.lower())
                with source.open("rb") as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out)
                seen[code] = target
                added.append(target.name)
            record = {
                "asset": "competitor_refs/" + seen[code].name,
                "section": section,
                "sha256": code,
            }
            if source.name != name:
                record["capture"] = name
            if record not in entry["assets"]:
                entry["assets"].append(record)
    save(path, data)
    return {"added": added, "skipped": skipped, "pages": data, "scan": scan(root)}


def overview(urls, root=None):
    """Read only gallery records. Never treat a local hit as a live variant check."""
    pages, invalid = {}, []
    for index, raw in enumerate(urls, 1):
        try:
            url = canonical(raw)
        except ValueError:
            invalid.append(index)
            continue
        pages.setdefault(url, {"inputs": [], "gallery": []})["inputs"].append(index)
    if root:
        root = root.resolve()
        manifest = root / "analysis/browser_sources.json"
        if manifest.is_file() and manifest.resolve() == manifest:
            data = read(manifest)
            checked = {}
            for url, page in pages.items():
                entry = data.get(url, {})
                if entry.get("status") != "ok":
                    continue
                for row in entry.get("assets", []):
                    if row.get("section") not in ("main", "gallery"):
                        continue
                    key = row.get("asset", "")
                    if not re.fullmatch(
                        r"competitor_refs/[a-f0-9]{64}\.(jpg|jpeg|webp|png)", key
                    ):
                        continue
                    file = root / "input" / key
                    if key not in checked:
                        checked[key] = (
                            sha(file)
                            if file.is_file()
                            and file.resolve() == file
                            and file.stat().st_nlink == 1
                            else None
                        )
                    if (
                        checked[key]
                        and checked[key] == row.get("sha256")
                        and key not in page["gallery"]
                    ):
                        page["gallery"].append(key)
    return {"pages": pages, "invalid_inputs": invalid}


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(
        description="Preview gallery sources offline without writing a project"
    )
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--project", type=Path)
    args = parser.parse_args()
    print(json.dumps(overview(args.urls, args.project)))
