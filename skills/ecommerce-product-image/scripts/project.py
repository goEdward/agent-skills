"""SKU-local storage, evidence and production plans. Inputs are never rewritten."""

import hashlib
import io
import json
import os
import re
import tempfile
import time
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
KINDS = ["self_photos", "supplier_photos", "competitor_refs", "backgrounds", "masks"]
FIELDS = [
    "shape",
    "contour",
    "aspect",
    "thickness",
    "structure",
    "color",
    "material",
    "texture",
    "reflectance",
    "component_count",
    "connections",
    "holes",
    "ports",
    "openings",
    "buttons",
    "print_direction",
    "logo",
    "text",
    "package",
    "accessories",
    "usage",
    "angles",
    "width",
    "height",
    "depth",
    "features",
]
MAX_PIXELS = 50_000_000


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf8", newline="\n"
    ) as f:
        f.write(data)
    os.replace(f.name, path)


def digest(x):
    return hashlib.sha256(
        json.dumps(x, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def picture(path):
    from PIL import Image, ImageCms, ImageOps

    require(path.stat().st_size <= 150_000_000, "input too large")
    with Image.open(path, formats=["PNG", "JPEG", "WEBP", "TIFF", "BMP"]) as im:
        require(
            im.width * im.height <= MAX_PIXELS and getattr(im, "n_frames", 1) == 1,
            "oversized or multi-frame",
        )
        src = ImageOps.exif_transpose(im)
        alpha = src.convert("RGBA").getchannel("A")
        profile = src.info.get("icc_profile")
        if profile:
            src = ImageCms.profileToProfile(
                src if src.mode in ("CMYK", "L", "RGB") else src.convert("RGB"),
                io.BytesIO(profile),
                ImageCms.createProfile("sRGB"),
                outputMode="RGB",
            )
        else:
            require(src.mode != "CMYK", "CMYK requires a profile")
        out = src.convert("RGB")
        out.putalpha(alpha)
        out.info.clear()
        return out


def valid_slot(name):
    require(
        isinstance(name, str)
        and re.fullmatch(r"MAIN|PT[0-9]{2}|A-PLUS(?:-[0-9]{2})?", name),
        "invalid slot",
    )
    return name


def config(root):
    return read(root / "settings.json")


def image_filename(root, index):
    """Human-facing exports only. Keep internal slot identifiers stable."""
    info = read(root / "input/product_info.json")
    keywords = (
        config(root).get("filename_keywords")
        or info.get("english_keywords")
        or info.get("title")
        or root.name
    )
    require(
        isinstance(keywords, str),
        "set filename_keywords to a short English product name",
    )
    words = re.findall(r"[a-z0-9]+", keywords.lower())
    slug = "-".join(words[:10])[:72].strip("-")
    if not re.search("[a-z]", slug):
        slug = "product"
    return f"{slug}-{index:02d}.jpg"


def init(root):
    require(not (root / "state.json").exists(), "already initialized")
    require(
        not root.exists()
        or all(x.name in ("input", ".studio.lock", ".intake") for x in root.iterdir()),
        "use a fresh SKU directory with input/ only",
    )
    if (root / "input/product_info.json").exists():
        require(
            read(root / "input/product_info.json")["sku"] == root.name, "SKU mismatch"
        )
    for sub in [
        *["input/" + k for k in KINDS],
        "analysis",
        "assets/previews",
        "assets/cutouts",
        "assets/masks",
        "assets/retouched",
        "prompts",
        "source_files",
        "candidates",
        "reports",
        "logs",
        "rejected",
        "output",
    ]:
        (root / sub).mkdir(parents=True, exist_ok=True)
    staged = root / ".intake/reports/preview"
    if staged.is_dir():
        staged.rename(root / "reports/preview")
    info = root / "input/product_info.json"
    if not info.exists():
        save(
            info,
            {
                "sku": root.name,
                "parent": None,
                "variant": None,
                "confirmed": {},
                "notes": [],
            },
        )
    require(read(info)["sku"] == root.name, "SKU mismatch")
    save(root / "settings.json", read(HOME / "config/defaults.json"))
    save(root / "rights.json", {})
    save(
        root / "state.json",
        {
            "sku": root.name,
            "created": time.time(),
            "active_seconds": 0,
            "jobs": {},
            "usage": {
                "agent_input": None,
                "agent_output": None,
                "cached": None,
                "reasoning": None,
                "agent_cost": None,
            },
        },
    )
    return scan(root)


def inventory(root):
    info = read(root / "input/product_info.json")
    require(
        info["sku"] == root.name == read(root / "state.json")["sku"], "SKU mismatch"
    )
    assets = {}
    for kind in KINDS:
        for f in sorted((root / "input" / kind).iterdir()):
            if f.name.startswith("."):
                continue
            require(
                f.is_file() and not f.is_symlink(),
                "use regular files in flat input folders",
            )
            assets[kind + "/" + f.name] = sha(f)
    return info, assets


def scan(root):
    info, assets = inventory(root)
    a = root / "analysis"
    old = (
        read(a / "asset_manifest.json")["files"]
        if (a / "asset_manifest.json").exists()
        else {}
    )
    files = {}
    for key, h in assets.items():
        cached = old.get(key, {})
        thumb = root / "assets/previews" / (h + ".png")
        if (
            cached.get("sha256") == h
            and thumb.exists()
            and sha(thumb) == cached.get("preview_sha")
        ):
            files[key] = cached
            continue
        path = root / "input" / key
        try:
            im = picture(path)
            size = im.size
            im.thumbnail((640, 640))
            im.save(thumb)
            files[key] = {
                "sha256": h,
                "size": size,
                "preview": thumb.relative_to(root).as_posix(),
                "preview_sha": sha(thumb),
            }
        except Exception as e:  # noqa: BLE001 - isolate image decoder failures per input
            files[key] = {"sha256": h, "error": type(e).__name__}
    manifest = {"sku": root.name, "files": files, "revision": digest([info, assets])}
    save(a / "asset_manifest.json", manifest)
    inherited = 0
    if (root / ".intake").exists():
        from intake import inherit

        inherited = inherit(root, files)
    defaults = {
        "product_identity": {
            "sku": root.name,
            "facts": {k: {"source": "unknown", "value": None} for k in FIELDS},
            "conflicts": [],
            "reviewed": [],
            "observations": {},
        },
        "product_constraints": {
            "angle_mode": "Strict",
            "protect": [
                "silhouette",
                "connections",
                "surface",
                "print",
                "text",
                "quantity",
            ],
            "forbid": ["new surfaces", "mirror", "invented claims"],
        },
        "competitor_analysis": {"studies": []},
        "visual_brief": {
            "positioning": "",
            "audience": "",
            "benefits": [],
            "environment": "",
            "palette": [],
            "typography": "",
            "lighting": "",
            "camera": "",
            "layout": "",
            "assumptions": [],
        },
    }
    for name, data in defaults.items():
        if not (a / (name + ".json")).exists():
            save(a / (name + ".json"), data)
    return {
        "revision": manifest["revision"],
        "count": len(files),
        "inherited_notes": inherited,
        "errors": [k for k, v in files.items() if "error" in v],
        "changed": sorted(
            k for k in set(old) | set(files) if old.get(k) != files.get(k)
        ),
    }


MIXED = ("main_scene", "main_effect")
HERO = ("main", "main_lifestyle", *MIXED)
REGIONS = ("product_box", "panel_box", "caption_box")


def snapshot(root):
    a = root / "analysis"
    info, inventory_hashes = inventory(root)
    m = read(a / "asset_manifest.json")
    require(
        m["revision"] == digest([info, inventory_hashes])
        and inventory_hashes == {k: v["sha256"] for k, v in m["files"].items()},
        "inputs changed; scan and review",
    )
    require(
        not any("error" in v for v in m["files"].values()), "resolve unreadable inputs"
    )
    profile, constraints, studies, brief = [
        read(a / (n + ".json"))
        for n in (
            "product_identity",
            "product_constraints",
            "competitor_analysis",
            "visual_brief",
        )
    ]
    require(
        profile["sku"] == root.name
        and profile.get("revision") == m["revision"]
        and set(profile["reviewed"]) == set(inventory_hashes),
        "review every asset and bind profile revision",
    )
    require(
        not any(not row.get("resolution") for row in profile["conflicts"]),
        "unresolved product conflict",
    )
    expected = {
        k
        for k in inventory_hashes
        if k.startswith(("self_photos/", "supplier_photos/", "competitor_refs/"))
    }
    observations = list(profile.get("observations", {}).items())
    require(
        all(
            k.startswith(("self_photos/", "supplier_photos/")) for k, _ in observations
        ),
        "store competitor observations with their studies",
    )
    for item in studies["studies"]:
        require(item["asset"].startswith("competitor_refs/"), "invalid reference")
        require("observation" in item, "missing image observations: " + item["asset"])
        observations.append((item["asset"], item["observation"]))
    missing = expected - {k for k, _ in observations}
    require(not missing, "missing image observations: " + ", ".join(sorted(missing)))
    for key, note in observations:
        require(
            isinstance(note, dict)
            and key in inventory_hashes
            and note.get("sha256") == inventory_hashes[key]
            and note.get("original_checked") is True,
            f"review missing or stale original: {key}",
        )
        require(
            any(
                isinstance(v, str) and v.strip()
                for k, v in note.items()
                if k not in ("sha256", "original_checked")
            ),
            "record visual notes: " + key,
        )
    from product_facts import canonical, resolve, unique
    from source_review import check_photo, collect

    rights = read(root / "rights.json")
    sources = collect(root, inventory_hashes, rights)
    facts = {}
    confirmed = unique(info["confirmed"])
    require(set(FIELDS) <= profile["facts"].keys(), "missing identity fields")
    for key, row in profile["facts"].items():
        src = row["source"]
        require(
            src in ("user", "photo", "supplier", "inference", "unknown"),
            "unknown evidence class",
        )
        value = row["value"]
        if src == "photo":
            asset = row.get("asset", "")
            require(
                asset in inventory_hashes and asset.startswith("self_photos/"),
                "invalid photo evidence",
            )
            check_photo(sources, rights, asset, key, value)
        if src == "user":
            require(
                canonical(key) in confirmed and confirmed[canonical(key)] == value,
                "missing user evidence: " + key,
            )
        if src in ("user", "photo") and value is not None and value != "":
            facts[key] = value
    facts, disputes = resolve(confirmed, facts)
    has_reference = any(r["use"] == "product" and r["trust"] for r in sources.values())
    require(
        (
            facts
            or has_reference
            or (not inventory_hashes and profile.get("finished_only") is True)
        )
        and brief["audience"]
        and brief["lighting"]
        and brief["camera"],
        "incomplete identity or brief",
    )
    require(
        constraints["angle_mode"]
        in ["Strict", "Conservative", "Multi-view", "3D-assisted"],
        "invalid angle mode",
    )
    refs = {k for k in inventory_hashes if k.startswith("competitor_refs/")}
    require(
        refs
        == {
            x["asset"]
            for x in studies["studies"]
            if (x.get("kind") and x.get("layout"))
            or (x.get("buyer_question") and x.get("new_design"))
        },
        "complete competitor studies",
    )
    return {
        "sku": root.name,
        "revision": m["revision"],
        "hashes": inventory_hashes,
        "facts": facts,
        **({"disputes": disputes} if disputes else {}),
        "brief": brief,
        "constraints": constraints,
        "rights": rights,
        **({"sources": sources, "confirmed": info["confirmed"]} if sources else {}),
        "review_hash": digest([profile, studies]),
    }


def asset(root, s, key, role="product"):
    require(key in s["hashes"], "unknown asset in this SKU")
    if key in s.get("finished_paths", {}):
        require(role in ("product", "reference"), "invalid finished reference role")
        path = root / s["finished_paths"][key]
        require(sha(path) == s["hashes"][key], "approved image changed")
        return path
    kind = key.split("/")[0]
    if role == "product":
        require(kind in KINDS[:2], "only own or licensed supplier products")
    elif role == "reference":
        require(
            kind in KINDS[:3], "reference must be an own, supplier or competitor image"
        )
    elif role == "background":
        require(kind == "backgrounds", "independent background required")
    else:
        require(kind == "masks", "mask folder required")
    h = s["hashes"][key]
    grant = s["rights"].get(key, {})
    if kind == "competitor_refs":
        require(
            grant.get("sha256") == h
            and grant.get("upload_approved") is True
            and grant.get("approval_evidence"),
            "user approval for competitor upload missing",
        )
    elif kind in ("supplier_photos", "backgrounds") or any(
        v == h and k.startswith(("supplier_photos/", "competitor_refs/"))
        for k, v in s["hashes"].items()
    ):
        require(
            grant.get("sha256") == h
            and grant.get("commercial_edit") is True
            and grant.get("evidence"),
            "commercial edit rights missing",
        )
    require(grant.get("blocked") is not True, "blocked asset")
    path = root / "input" / key
    require(sha(path) == h, "asset changed")
    return path


def plan_profile(state):
    """Layout-only supplier notes do not affect product evidence or grant rights."""
    sources = state.get("sources", {})
    if not sources:
        return digest(state)
    data = dict(state)
    data["sources"] = {
        k: v
        for k, v in sources.items()
        if not (k.startswith("supplier_photos/") and v["use"] == "layout")
    }
    if not data["sources"]:
        del data["sources"], data["confirmed"]
    return digest(data)


def plan(root, kinds=None, sequence=False, *, append=False):
    if kinds == ["a-plus"]:
        from aplus import module_plan

        return module_plan(root)
    require("a-plus" not in (kinds or []), "use aplus separately")
    require(
        not (sequence and kinds), "choose ordered references or explicit shot types"
    )
    a = root / "analysis"
    s = snapshot(root)
    shots = read(HOME / "templates/shots.json")
    cfg = config(root)
    analysis = read(a / "competitor_analysis.json")
    studies = analysis["studies"]
    references = []
    if sequence:
        references = [
            item
            for item in studies
            if item.get("use", True) and item.get("kind") != "a-plus"
        ]
        require(
            references
            and all(item.get("kind") and item.get("layout") for item in references),
            "choose a reference sequence and tag each kind and layout",
        )
        kinds = [item["kind"] for item in references]
    elif not kinds and analysis.get("designs"):
        references = analysis["designs"]
        allowed = {item["asset"] for item in studies if item.get("use", True)}
        kinds = []
        for item in references:
            require(
                item.get("layout")
                and item.get("objective")
                and item["kind"] != "a-plus",
                "complete independent Listing designs",
            )
            require(
                set(item.get("inspired_by", [])) <= allowed,
                "unknown or excluded reference",
            )
            kinds.append(item["kind"])
    elif not kinds and studies:
        # Preserve useful category coverage without inheriting another product's copy or sequence.
        available = {x.get("kind") for x in studies if x.get("use", True)}
        kinds = [
            k
            for k in (
                "main",
                "lifestyle",
                "feature",
                "dimensions",
                "detail",
                "interaction",
                "contents",
                "comparison",
                "effect",
                "white",
            )
            if k in available or (k == "main" and available.intersection(MIXED))
        ]
    if not kinds:
        kinds = [
            "main",
            "lifestyle",
            "dimensions",
            "detail",
            "feature",
            "interaction",
            "contents",
        ]
    from source_review import primary_sources

    sources = primary_sources(s)
    rows = {}
    for i, k in enumerate(kinds):
        require(k in shots, "unknown shot " + k)
        name = "MAIN" if k in HERO else f"PT{len(rows) + 1 - int('MAIN' in rows):02}"
        valid_slot(name)
        require(name not in rows, "choose one primary reference per plan")
        route, objective, scene = shots[k]
        rows[name] = {
            "kind": k,
            "route": route,
            "objective": objective,
            "scene": scene,
            "size": cfg["size"],
            "source": sources[0] if len(sources) == 1 else "",
            "roles": {},
            "edit": "background only",
            "layout": s["brief"]["layout"],
            "mode": "Strict"
            if k in (*HERO, "white", "effect")
            else s["constraints"]["angle_mode"],
            "ready": False,
        }
        if references:
            ref = references[i]
            row = rows[name]
            row["layout"] = ref["layout"]
            if sequence:
                row["reference"] = ref["asset"]
            else:
                row["inspired_by"] = ref.get("inspired_by", [])
            if k in (*MIXED, "main_lifestyle", "lifestyle", "interaction", "effect"):
                require(ref.get("scene"), "describe the matching setting or effect")
            if ref.get("scene") and k not in ("main", "white"):
                row["scene"] = ref["scene"]
            if k in ("main_lifestyle", "lifestyle") and ref.get("requires_contact"):
                row.update(
                    route="C",
                    requires_contact=True,
                    edit="Preserve actual loaded subject and contact edges. No invented occlusion.",
                )
            for field in ("camera", "lighting", "objective"):
                if ref.get(field):
                    row[field] = ref[field]
            for key in REGIONS:
                if key in ref and (k not in ("main", "white") or key == "product_box"):
                    row[key] = ref[key]
        if (
            not references
            and k in ("main_lifestyle", "lifestyle")
            and any(
                ref.get("requires_contact")
                and ref.get("use", True)
                and ref.get("kind") == k
                for ref in studies
            )
        ):
            rows[name].update(requires_contact=True, route="C")
        if k in MIXED:
            rows[name].update(
                panel_source="",
                edit="Use two verified photographs on white. No invented effect.",
            )
        elif k == "effect":
            rows[name].update(
                edit="Preserve the observed effect and all supporting evidence."
            )
    hero = next((r for r in rows.values() if r["kind"] == "lifestyle"), None)
    if hero:
        hero["priority"] = "hero"
    path = a / "image_plan.json"
    if path.exists():
        previous = read(path)
        save(a / ("previous-" + digest(previous)[:16] + ".json"), previous)
        if append:
            from providers.preflight import pilot_for

            require(
                previous["profile"] in (plan_profile(s), digest(s)),
                "profile changed before append",
            )
            old = previous["shots"]
            listing = [k for k in old if not k.startswith("A-PLUS")]
            if listing:
                previous.setdefault("pilots", {})["listing"] = pilot_for(
                    previous, listing[0]
                )
            index = max([int(k[2:]) for k in listing if k.startswith("PT")], default=0)
            added = []
            for slot, item in rows.items():
                if slot != "MAIN":
                    index += 1
                    slot = valid_slot(f"PT{index:02}")
                require(
                    slot not in old,
                    "main already planned, choose a white or lifestyle alternative",
                )
                old[slot] = item
                added.append(slot)
            save(path, previous)
            return added
        if previous["profile"] in (plan_profile(s), digest(s)):
            rows.update(
                {k: v for k, v in previous["shots"].items() if v["kind"] == "a-plus"}
            )
    save(path, {"profile": plan_profile(s), "shots": rows})
    return [k for k, v in rows.items() if v["kind"] != "a-plus"]


def job(root, slot, *, cache=None):
    valid_slot(slot)
    # One snapshot per read-only phase. Submission preflight owns a fresh cache.
    key = ("snapshot", root)
    if cache is None:
        cache = {}
    if key not in cache:
        cache[key] = snapshot(root)
    s = cache[key]
    plan = read(root / "analysis/image_plan.json")
    require(plan["profile"] in (plan_profile(s), digest(s)), "profile changed; replan")
    from features import apply

    row = plan["shots"][slot]
    s = apply(root, s, row)
    require(row["ready"] is True, "finish shot design and set ready")
    require((slot == "MAIN") == (row["kind"] in HERO), "main slot mismatch")
    require(row["kind"] in read(HOME / "templates/shots.json"), "unknown kind")
    require(
        row["mode"] in ("Strict", s["constraints"]["angle_mode"]),
        "angle exceeds constraints",
    )
    require(row["route"] in ("A", "B", "C", "D", "E", "F"), "route")
    if row["kind"] in ("main", "white"):
        require(
            row["mode"] == "Strict" and row["route"] in ("A", "C", "D"),
            "strict white only",
        )
    if row.get("requires_contact"):
        require(
            row.get("full_photo") or row.get("loaded_subject_verified") is True,
            "need real loaded subject or full scene photo",
        )
    if row.get("full_photo"):
        require(
            row["kind"] in ("lifestyle", "interaction")
            and row["route"] == "A"
            and row["mode"] == "Strict",
            "full photo requires a real, unmodified scene",
        )
    if row["kind"] in (*MIXED, "effect"):
        require(
            row["mode"] == "Strict"
            and row["route"] == ("E" if row["kind"] in MIXED else "A"),
            "use real images for effect and inset",
        )
    from source_review import check_sources

    if "finished" in row:
        from finished import resolve

        s = resolve(root, s, row)
    else:
        check_sources(s, row)
    asset(root, s, row["source"])
    if row.get("panel_source"):
        require(row["kind"] in MIXED, "unexpected panel")
        asset(root, s, row["panel_source"])
        require(
            s["hashes"][row["source"]] != s["hashes"][row["panel_source"]],
            "use a distinct scene or effect photo",
        )
    for field in REGIONS:
        if field in row:
            box = row[field]
            require(
                isinstance(box, list)
                and len(box) == 4
                and all(type(x) in (int, float) for x in box)
                and 0 <= box[0] < box[2] <= 1
                and 0 <= box[1] < box[3] <= 1,
                "invalid " + field,
            )
    w, h = row["size"]
    if "shared_mobile" in row:
        require(
            row["kind"] == "a-plus" and "tier" in row and row["shared_mobile"] is True,
            "invalid shared crop",
        )
    if row["kind"] == "a-plus" and "tier" in row:
        from aplus import validate

        validate(row)
    floor = 200 if row["kind"] == "a-plus" else 256
    require(
        all(type(n) == int and floor <= n <= 8192 for n in (w, h))
        and w * h <= 24000000,
        "invalid output size",
    )
    require(row["source"] not in row["roles"], "primary already linked")
    for key in row["roles"]:
        asset(root, s, key, "reference")
    if row.get("background"):
        asset(root, s, row["background"], "background")
    if row.get("mask"):
        asset(root, s, row["mask"], "mask")
    if row["route"] in ("C", "D"):
        refs = [row["source"], *row["roles"]]
        require(
            len(refs) <= 3 and len({s["hashes"][k] for k in refs}) == len(refs),
            "use up to three distinct references",
        )
        require(
            all(isinstance(v, str) and v.strip() for v in row["roles"].values()),
            "describe complementary references",
        )
        if row["route"] == "D":
            require(len(refs) >= 2, "multiple views needed")
    return s, row


def prompt(root, slot, s, row, *, resolved_copy=None):
    from product_facts import CORE, IDENTITY, bind_copy

    original = row
    row = bind_copy(row, s)
    if resolved_copy is not None:
        resolved_copy.update(
            {
                k: row[k]
                for k in ("objective", "scene", "layout", "source_role", "roles")
                if k in row and row[k] != original[k]
            }
        )
    cfg = config(root)
    if row.get("_use_composition", True):
        row = dict(row, _use_composition=True)
        if row["kind"] in ("dimensions", "detail", "contents", "main", "white"):
            row["isolated"] = True
    bg = row["route"] == "B"
    labels = row.get("approved_labels", [])
    require(
        isinstance(labels, list)
        and all(isinstance(x, str) and x.strip() for x in labels),
        "invalid labels",
    )
    require(
        not labels or (not bg and row["kind"] not in (*HERO, "white")),
        "no labels on hero",
    )
    from market_units import labels_for

    if "display_units" in row:
        cfg = dict(cfg, display_units=row["display_units"])
    if labels:
        labels = labels_for(row, cfg)
        row = dict(row, approved_labels=labels)
    lettering = (
        "Render only these exact labels, once each. No watermark. "
        + json.dumps(labels, ensure_ascii=False)
        if labels
        else "No text, watermark or overlays."
    )
    if "use_style" in row:
        lettering = "Preserve original physical markings exactly. " + (
            lettering if labels else "No added text, watermark or overlays."
        )
    modules = {
        "Product identity": s["facts"]
        if not bg
        else "Empty plate only. Product added locally.",
        "Source image roles": ["no product uploads"]
        if bg
        else [
            row.get("source_role", "primary identity"),
            *row["roles"].values(),
            *(
                ["verified " + row["kind"] + " photo"]
                if row.get("panel_source")
                else []
            ),
        ],
        "Preservation": s["constraints"],
        "Objective": row["objective"],
        "Audience": s["brief"]["audience"],
        "Scene": row["scene"],
        "Perspective": row.get("camera", s["brief"]["camera"]),
        "Lighting": row.get("lighting") or s["brief"]["lighting"],
        "Composition": row["layout"],
        "Frame regions (left, top, right, bottom)": {
            k: row[k] for k in REGIONS if k in row
        },
        "Appearance": "physical surface and coherent reflections"
        if bg
        else s["facts"].get("texture", "match the evidence"),
        "Editable": row["edit"],
        "Protected": "reserved negative space" if bg else s["constraints"]["protect"],
        "Originality": "Independent set, props, lighting and layout. No reference trade dress.",
        "Avoid": lettering
        + " No extra items or claims."
        + (", no product" if bg else ""),
        "Output": [cfg["market"], cfg["language"], row["size"], slot],
        "Correction": row.get("repair", "none"),
    }
    if row.get("finished"):
        modules["Originality"] = (
            "Follow this shot's objective and the approved image guidance."
        )
        if row["finished"]["style"]:
            modules["Lighting"] = (
                row.get("lighting") or "Follow the approved image where compatible."
            )
    data = "\n".join(
        k + ": " + json.dumps(v, ensure_ascii=False) for k, v in modules.items()
    )
    series_style = (
        s["brief"].get("series_style", "")
        if not row.get("isolated") and row.get("use_style", True)
        else ""
    )
    if row.get("art_direction"):
        require(not bg or not row.get("roles"), "background is text only")
        protected = IDENTITY if "use_style" in row else CORE

        keys = dict.fromkeys(
            [
                *(
                    k
                    for k in row.get("fact_keys", s["facts"])
                    if k in s["facts"] or k not in s.get("updates", {})
                ),
                *(k for k in protected if k in s["facts"]),
            ]
        )
        require(
            bg or all(k in s["facts"] for k in keys),
            "resolve missing fact_keys before preview",
        )
        facts = [] if bg else [f"{k}: {s['facts'][k]}" for k in keys]
        refs = (
            [
                "Image 1: "
                + row.get(
                    "source_role", "Primary product appearance and relative scale."
                ),
                *[f"Image {i}: {v}" for i, v in enumerate(row["roles"].values(), 2)],
            ]
            if not bg
            else []
        )
        lines = [
            row["objective"],
            *refs,
            ", ".join(facts),
            row["scene"],
            row["art_direction"],
            row.get("camera", "") if row.get("_use_composition") else "",
            row.get("lighting", "") if row.get("_use_composition") else "",
            row.get("layout", "") if row.get("_use_composition") else "",
            series_style,
            row.get("repair", ""),
            lettering,
        ]
        data = "\n".join(line.strip() for line in lines if line.strip())
    elif series_style:
        data += "\nSeries style: " + series_style
    if row.get("_use_composition"):
        if row["kind"] == "detail":
            data += "\nTight detail crop of the specified area only."
            if "use_style" not in row:
                data += " No full-scene replica of the pilot."
        if "use_style" not in row and row["kind"] in (
            "detail",
            "contents",
            "dimensions",
        ):
            data += "\nPilot supplies product appearance only. Follow this shot's framing. Exclude unrelated pilot props and background."
        if row.get("measurement_lines"):
            lines = row["measurement_lines"]
            require(
                row["kind"] == "dimensions"
                and isinstance(lines, list)
                and len(lines) == len(labels) > 0
                and all(isinstance(t, str) and t.strip() for t in lines),
                "pair each dimension label with its part, axis and endpoints",
            )
            for label, placement in zip(labels, lines):
                data += f"\nPlace {label!r} at {placement}."
    if row["route"] in ("C", "D"):
        data += "\nDeliver one complete finished image with the actual product. Preserve construction, side-specific finishes, colors and relative scale."
        if row["kind"] in ("main", "white"):
            data += "\nPure white background. Show only included items, entirely visible. No props or added text."
    if (
        row.get("_anchor_index")
        and "use_style" in row
        and not row.get("use_product_pilot")
    ):
        data += f"\nImage {row['_anchor_index']} is an optional lighting reference only. Original product photos control all product details. Do not copy generated defects, props, layout or text."
    elif row.get("_anchor_index") and not row.get("use_product_pilot"):
        data += f"\nImage {row['_anchor_index']} is the approved generated visual reference. Match its product color rendering, finish and photographic style closely. Earlier original photos control identity, geometry, material, count, connections, dimensions and every factual conflict. Follow this shot's own layout and lighting. Do not copy the reference background, props, framing, text or defects."
    if row.get("variant_direction"):
        data += "\nShot direction: " + row["variant_direction"]
    if row.get("ratio") and not row.get("shared_mobile"):
        data += f"\nCompose for {row['ratio']} and final crop {row['size'][0]}x{row['size'][1]}. Keep product and important details inside the crop."
    elif row.get("art_direction") and row["size"][0] == row["size"][1]:
        data += "\nSquare photograph."
    if "revision" in row:
        from revisions import edit_prompt

        data = edit_prompt(row)
        core = {k: v for k, v in s["facts"].items() if k in IDENTITY}
        if core and not bg:
            data += "\nVerified product identity: " + json.dumps(
                core, ensure_ascii=False
            )
    if row.get("design_layout"):
        data += (
            f"\nA+ layout: {row['design_layout']}. Make the benefit visible, preserve exact variety and quantity."
            " Never clone motifs as filler. Repeat only to show a verified pairing or quantity."
        )
        if not row.get("shared_mobile"):
            data += (" Recompose for mobile with a clear focal point. Stack steps or use a compact grid. Keep labels large."
                     if row["device"] == "mobile" else
                     " Use the wide desktop frame with large evidence and short readable labels.")
            data += " Keep all key content inside the center 90% of both dimensions."
        if row.get("motifs"):
            data += "\nShow exactly these listed motifs, each once unless the verified repetition below applies: " + json.dumps(row["motifs"], ensure_ascii=False) + "."
            if row.get("repeat_reason"):
                data += " Verified repetition: " + row["repeat_reason"] + "."
    if row.get("design_layout"):
        data += (
            f"\nA+ layout: {row['design_layout']}. Make the benefit visible, preserve exact variety and quantity."
            " Never clone motifs as filler. Repeat only to show a verified pairing or quantity."
        )
        if not row.get("shared_mobile"):
            data += (
                " Recompose for mobile with a clear focal point. Stack steps or use a compact grid. Keep labels large."
                if row["device"] == "mobile"
                else " Use the wide desktop frame with large evidence and short readable labels."
            )
            data += " Keep all key content inside the center 90% of both dimensions."
    if row.get("shared_mobile"):
        data += (
            "\nCreate one premium 16:9 A+ master image for both the 1464x600 desktop crop and 600x450 mobile crop."
            " Compose an editorial product campaign, with one dominant visual idea, deliberate depth, confident scale and polished art direction."
            " Make the benefit visible in the product arrangement or action. Respect verified quantities and variety."
            " Do not fill space by cloning samples or inventing variants. Repeat only to demonstrate a supported quantity or pairing."
            " Keep the complete visual evidence within the central 70% of width and 68% of height."
            " Extend color and atmosphere to every edge. Avoid mockup frames, crop marks and generic stock scenes."
        )
        if labels:
            data += (
                " Typeset only the approved labels once each. Preserve spelling and punctuation."
                " Keep all words inside the central 60% width and 55% height, beside the evidence, away from the top and bottom."
            )
        elif not row.get("revision"):
            data += " Do not add text, watermark or overlays."
    if labels:
        from market_units import market_code

        system = {
            "US": "US customary units and decimal points",
            "DE": "metric units and decimal commas",
        }.get(market_code(cfg))
        if system:
            data += f"\nUse {system} for added measurements. Render only the approved labels. Do not add conversions or alter markings printed on the physical product."
    if row.get("_anchor_index") and row.get("use_product_pilot"):
        data += (
            f"\nImage {row['_anchor_index']} is the user-approved generated product appearance reference. "
            "Keep this same product recognizable across views. Preserve its silhouette, proportions, "
            "color, finish, connections and markings only where supported by the product evidence. "
            "User corrections and original product evidence override the generated image. "
            "Never copy its errors, added text, props, background or framing. "
            + (
                "Use its lighting as a secondary guide."
                if row.get("use_style")
                else "Choose lighting and composition for this shot independently."
            )
        )
    if not bg and row.get("finished"):
        from finished import guidance

        data += "\n" + guidance(row)
    elif not bg and s.get("sources"):
        from source_review import guidance

        limits = guidance(s, row)
        if limits:
            data += "\n" + limits
    if not bg and s.get("updates"):
        from features import instructions

        data += instructions(s)
    if "artwork" in row:
        import artwork

        items = artwork.placements(s, row)
        data += "\n" + artwork.instructions(items, "revision" in row)
    path = root / "prompts" / (slot + "-" + digest(data)[:16] + ".txt")
    if not path.exists():
        path.write_text(data, encoding="utf8")
    require(path.read_text(encoding="utf8") == data, "prompt altered")
    return data
