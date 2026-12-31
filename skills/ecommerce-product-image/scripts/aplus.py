"""Opt-in A+ planning, shared/mobile image slots and offline page proofs."""

from html import escape
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from uuid import uuid4

from market_units import localize
from project import (
    HOME,
    config,
    digest,
    job,
    plan_profile,
    read,
    require,
    save,
    snapshot,
    valid_slot,
)

RATIOS = {
    (1464, 600): "21:9",
    (600, 450): "4:3",
    (650, 350): "16:9",
    (970, 600): "3:2",
    (970, 300): "4:1",
    (300, 300): "1:1",
    (220, 200): "1:1",
}


def module_plan(root, modules=(), tier="premium"):
    catalog = read(HOME / "templates/aplus.json")[tier]
    modules = modules or (
        ["full", "dual", "carousel"]
        if tier == "premium"
        else ["header", "three", "overlay"]
    )
    s = snapshot(root)
    path = root / "analysis/image_plan.json"
    plan = read(path) if path.exists() else {"profile": plan_profile(s), "shots": {}}
    require(
        plan["profile"] in (plan_profile(s), digest(s)),
        "profile changed; review listing before adding A+",
    )
    require(
        not any(r["kind"] == "a-plus" for r in plan["shots"].values()),
        "edit existing A+ slots",
    )
    added = {}
    from source_review import primary_sources

    sources = primary_sources(s)
    for group, name in enumerate(modules, 1):
        require(name in catalog, "unknown module for tier")
        tpl = catalog[name]
        for panel in range(1, tpl["count"] + 1):
            for device in ("desktop", "mobile"):
                if device not in tpl:
                    continue
                size = tpl[device]
                slot = valid_slot(f"A-PLUS-{len(added) + 1:02}")
                added[slot] = {
                    "kind": "a-plus",
                    "tier": tier,
                    "module": name,
                    "group": group,
                    "panel": panel,
                    "device": device,
                    "size": size,
                    "ratio": RATIOS[tuple(size)],
                    "route": "E",
                    "source": sources[0] if len(sources) == 1 else "",
                    "roles": {},
                    "objective": "Show a distinct, verified product benefit.",
                    "scene": "",
                    "layout": s["brief"]["layout"],
                    "mode": "Strict",
                    "edit": "Preserve product geometry and finish.",
                    "headline": "",
                    "body": "",
                    "alt": "",
                    "priority": "hero"
                    if group == panel == 1
                    and device == "desktop"
                    and name in ("full", "header")
                    else "standard",
                    "ready": False,
                }
    if path.exists():
        save(path.with_name("previous-" + digest(plan)[:16] + ".json"), plan)
    plan["shots"].update(added)
    save(path, plan)
    return list(added)


def validate(row):
    require(row["device"] in ("desktop", "mobile"), "invalid device")
    t = read(HOME / "templates/aplus.json")[row["tier"]][row["module"]]
    require(
        row["size"] == t[row["device"]] and row["ratio"] == RATIOS[tuple(row["size"])],
        "module dimensions changed",
    )
    require(1 <= row["panel"] <= t["count"], "invalid panel")


def proof(root):
    parent = root / "reports/aplus"
    parent.mkdir(exist_ok=True)
    final = parent / uuid4().hex
    with TemporaryDirectory(dir=parent) as staging:
        out = Path(staging) / "proof"
        out.mkdir()
        build_pages(root, out)
        out.rename(final)
    return {
        "proofs": ["desktop.html", "mobile.html"],
        "directory": str(final),
        "copy": "copy.json",
        "status": "preview",
    }


def build_pages(root, out):
    from PIL import Image
    from product_facts import bind_copy

    plan = read(root / "analysis/image_plan.json")
    groups, copy = {}, {}
    cfg = config(root)
    cache = {}
    for slot, item in plan["shots"].items():
        if item["kind"] != "a-plus":
            continue
        state, row = job(root, slot, cache=cache)
        row = bind_copy(row, state)
        validate(row)
        require(row["alt"].strip(), "describe the image for accessible copy")
        path = root / "candidates/selection" / (slot + ".jpg")
        require(path.is_file(), f"{slot}: select a candidate with choose before proof")
        with Image.open(path) as im:
            require(
                list(im.size) == row["size"] and im.format == "JPEG",
                "review selected image size and format",
            )
            im.load()
        (out / row["device"]).mkdir(exist_ok=True)
        copyfile(path, out / row["device"] / (slot + ".jpg"))
        copy[slot] = {
            k: localize(row[k], cfg) if k in ("headline", "body", "alt") else row[k]
            for k in (
                "tier",
                "module",
                "group",
                "panel",
                "device",
                "headline",
                "body",
                "alt",
            )
        }
        groups.setdefault(row["group"], {}).setdefault(row["device"], []).append(slot)
    require(groups, "no A+ modules")
    catalog = read(HOME / "templates/aplus.json")
    desktop_width = 970 if next(iter(copy.values()))["tier"] == "basic" else 1464
    for device, width in (("desktop", desktop_width), ("mobile", 390)):
        sections = []
        for group, devices in sorted(groups.items()):
            first = copy[devices["desktop"][0]]
            tpl = catalog[first["tier"]][first["module"]]
            expected = {d for d in ("desktop", "mobile") if d in tpl}
            require(set(devices) == expected, "incomplete device set")
            slots = sorted(
                devices.get(device, devices["desktop"]), key=lambda s: copy[s]["panel"]
            )
            require(
                [copy[s]["panel"] for s in slots] == list(range(1, tpl["count"] + 1)),
                "incomplete panel set",
            )
            cards = []
            for slot in slots:
                r = copy[slot]
                require(
                    (r["tier"], r["module"]) == (first["tier"], first["module"]),
                    "mixed group",
                )
                cards.append(
                    f'<article><img src="{r["device"]}/{slot}.jpg" alt="{escape(r["alt"])}"><h2>{escape(r["headline"])}</h2><p>{escape(r["body"])}</p></article>'
                )
            layout = "carousel" if first["module"] == "carousel" else "grid"
            cols = 1 if device == "mobile" else len(slots)
            sections.append(
                f'<section class="{layout}" style="--cols:{cols}">{"".join(cards)}</section>'
            )
        html = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>A+ layout proof</title>
<style>body{font:16px system-ui;color:#191919;margin:auto}section{margin-bottom:24px;gap:12px}
.grid{display:grid;grid-template-columns:repeat(var(--cols),minmax(0,1fr))}
.carousel{display:flex;overflow:auto;scroll-snap-type:x mandatory}.carousel article{flex:0 0 100%;scroll-snap-align:start}
img{width:100%;display:block}article{min-width:0}h2,p{margin:8px}</style>"""
        page = (
            html + f'<body style="max-width:{width}px">' + "".join(sections) + "</body>"
        )
        (out / (device + ".html")).write_text(page, encoding="utf8")
    save(out / "copy.json", copy)
