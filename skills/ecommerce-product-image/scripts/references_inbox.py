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
    path = root / "analysis/browser_sources.json"
    data = read(path) if path.exists() else {}
    for url in urls:
        clean = canonical(url)
        data.setdefault(clean, {"status": "pending", "assets": []})
    save(path, data)
    (root / "incoming").mkdir(exist_ok=True)
    return list(dict.fromkeys(map(canonical, urls)))


def ingest(root):
    """Only accept files already observed and saved by the host browser."""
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
        for row in page["assets"]:
            section, name = row["section"], row["file"]
            if (
                section not in ("main", "gallery", "basic", "premium", "brand", "aplus")
                or row.get("selected") is not True
            ):
                skipped.append(section)
                continue
            require(
                re.fullmatch(
                    r"[A-Za-z0-9_-]+\.(?:jpg|jpeg|webp|png)", name, re.IGNORECASE
                ),
                "invalid capture name",
            )
            source = incoming / name
            require(
                source.is_file() and source.resolve().parent == incoming.resolve(),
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
            if record not in entry["assets"]:
                entry["assets"].append(record)
    save(path, data)
    return {"added": added, "skipped": skipped, "pages": data, "scan": scan(root)}
