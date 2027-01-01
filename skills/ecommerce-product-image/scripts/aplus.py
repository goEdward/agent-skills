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
    sha,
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


def shared_reference_slots(shots, requests):
    """Flag a single shared input across different modules for offline planning."""
    groups = {}
    for req in requests:
        row = shots[req["slot"].split("~")[0]]
        refs = req.get("references", [])
        if row["kind"] == "a-plus" and len(refs) == 1:
            groups.setdefault(refs[0], {}).setdefault(row["group"], []).append(
                req["slot"]
            )
    return [
        [slot for slots in modules.values() for slot in slots]
        for modules in groups.values()
        if len(modules) > 1
    ]


def module_plan(
    root, modules=(), tier="premium", *, separate=False, append=False, outline=False
):
    from aplus_design import design

    items = design(root, modules, tier, separate=separate, outline=outline)
    s = snapshot(root)
    path = root / "analysis/image_plan.json"
    plan = read(path) if path.exists() else {"profile": plan_profile(s), "shots": {}}
    require(
        plan["profile"] in (plan_profile(s), digest(s)),
        "profile changed; review listing before adding A+",
    )
    require(
        append or not any(r["kind"] == "a-plus" for r in plan["shots"].values()),
        "edit existing A+ slots",
    )
    added = {}
    from source_review import primary_sources

    sources = primary_sources(s)
    prior = {k: r for k, r in plan["shots"].items() if r["kind"] == "a-plus"}
    require(all(r.get("tier") == tier for r in prior.values()), "keep the same A+ tier")
    offset = max((int(k[-2:]) for k in prior), default=0)
    first = 1 + max((r["group"] for r in prior.values()), default=0)
    for group, (name, tpl, shared, card) in enumerate(items, first):
        for panel in range(1, tpl["count"] + 1):
            for device in ("desktop", "mobile"):
                if device not in tpl or (shared and device == "mobile"):
                    continue
                size = tpl[device]
                slot = valid_slot(f"A-PLUS-{offset + len(added) + 1:02}")
                added[slot] = {
                    "kind": "a-plus",
                    "tier": tier,
                    "module": name,
                    "group": group,
                    "panel": panel,
                    "device": device,
                    "size": size,
                    "ratio": "16:9" if shared else RATIOS[tuple(size)],
                    **({"shared_mobile": True} if shared else {}),
                    "route": "E",
                    "source": sources[0] if len(sources) == 1 else "",
                    "roles": {},
                    "objective": card.get(
                        "takeaway", "Show a distinct, verified product benefit."
                    ),
                    "scene": card.get("visual", ""),
                    **({"design_layout": card["layout"]} if card else {}),
                    **{
                        k: card[k]
                        for k in (
                            "people",
                            "question",
                            "purpose_id",
                            "essential_bounds",
                            "mobile_readable",
                            "evidence",
                            "motifs",
                            "repeat_reason",
                        )
                        if k in card
                    },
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


def mobile_only(root, slot):
    """Append one independent 4:3 shot. Keep the approved desktop recipe intact."""
    path = root / "analysis/image_plan.json"
    plan = read(path)
    rows = plan["shots"]
    source = rows[valid_slot(slot)]
    require(source.get("shared_mobile"), "select a shared A+ slot")
    validate(source)
    require(
        not any(r.get("mobile_for") == slot for r in rows.values()),
        "choose a shared panel without a mobile replacement",
    )
    new = valid_slot(
        f"A-PLUS-{1 + max(int(k[-2:]) for k in rows if k.startswith('A-PLUS-')):02}"
    )
    save(path.with_name("previous-" + digest(plan)[:16] + ".json"), plan)
    row = {
        k: source[k]
        for k in (
            "kind",
            "tier",
            "module",
            "group",
            "panel",
            "source",
            "roles",
            "objective",
            "scene",
            "layout",
            "mode",
            "headline",
            "body",
            "alt",
            "finished",
            "artwork",
            "fact_keys",
            "design_layout",
            "question",
            "purpose_id",
            "evidence",
            "motifs",
            "repeat_reason",
            "approved_labels",
            "people",
            "priority_reference",
            "source_role",
        )
        if k in source
    }
    rows[new] = dict(
        row, device="mobile", mobile_for=slot, size=[600, 450], ratio="4:3", ready=False
    )
    save(path, plan)
    return [new]


def shared_slots(shots):
    replaced = set()
    for row in shots.values():
        if "mobile_for" in row:
            key = row["mobile_for"]
            require(
                key in shots and key not in replaced,
                "missing or duplicate mobile replacement",
            )
            replaced.add(key)
            base = shots[key]
            require(
                base.get("shared_mobile")
                and row.get("device") == "mobile"
                and all(
                    row[k] == base[k] for k in ("tier", "module", "group", "panel")
                ),
                "wrong mobile replacement",
            )
    return {key for key, row in shots.items() if row.get("shared_mobile")} - replaced


def selected_mobile(root, slot, desktop):
    """Only use the pair bound to this exact selection by choose."""
    folder = root / "candidates/selection"
    mobile = folder / (valid_slot(slot) + "-mobile.jpg")
    binding = read(folder / (slot + "-pair.json"))
    require(
        binding["desktop"] == sha(desktop) and binding["mobile"] == sha(mobile),
        "selected crops changed, choose both again",
    )
    return mobile


def validate(row):
    require(row["device"] in ("desktop", "mobile"), "invalid device")
    t = read(HOME / "templates/aplus.json")[row["tier"]][row["module"]]
    shared = row.get("shared_mobile")
    if shared:
        require(
            row["device"] == "desktop" and t.get("mobile") == [600, 450],
            "invalid dual crop",
        )
    require(
        row["size"] == t[row["device"]]
        and row["ratio"] == ("16:9" if shared else RATIOS[tuple(row["size"])]),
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
    shared = shared_slots(plan["shots"])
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
        if slot in shared:
            mobile = selected_mobile(root, slot, path)
            key = slot + "-mobile"
            (out / "mobile").mkdir(exist_ok=True)
            copyfile(mobile, out / "mobile" / (key + ".jpg"))
            copy[key] = dict(copy[slot], device="mobile")
            groups[row["group"]].setdefault("mobile", []).append(key)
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
