"""Compare recorded observations. No image inference, uploads or rights grants."""

from product_facts import COUNT, INDEPENDENT, canonical, normalized, resolve, unique
from project import read, require

NOTES = "analysis/visual_observations.json"
ORIGINS = ("owner", "supplier", "third_party", "unknown")
FORMS = ("original", "retouched", "scene", "render", "unknown")
MATCHES = ("exact", "variant", "similar", "unknown")
USES = ("product", "detail", "layout")
# Only visible attributes may guide appearance. Text claims, material composition,
# measurements and pack counts need independent evidence.
SHARED = {
    "shape",
    "contour",
    "structure",
    "connections",
    "holes",
    "ports",
    "openings",
    "buttons",
}


VISIBLE = SHARED | {
    "aspect",
    "print_direction",
    "pattern",
    "texture",
    "color",
    "reflectance",
    "side_finishes",
    "construction",
    "components",
    "markings",
}


def check_photo(sources, rights, key, field, value=None, *, correction=False):
    field = canonical(field)
    spec = sources.get(key)
    if value is not None:
        require(field not in INDEPENDENT, f"{field} requires independent confirmation")
        recorded = {**spec["values"], **spec.get("observed", {})} if spec else {}
        if field in recorded:
            require(
                normalized(value) == normalized(recorded[field]),
                f"{field} differs from the recorded photo observation",
            )
        elif correction:
            raise ValueError(f"record the visible {field} on this photo first")
    require(
        key.startswith("self_photos/")
        and not rights.get(key, {}).get("blocked")
        and (
            not spec
            or (
                spec["form"] == "original"
                and spec["match"] == "exact"
                and spec["use"] != "layout"
                and field not in {canonical(k) for k in spec["uncertain"]}
                and (field not in VISIBLE or field in spec["trust"])
            )
        ),
        "use current original photo evidence",
    )


def classification(source, row, origin, form, match, use, trust):
    require(
        source.startswith(("self_photos/", "supplier_photos/")),
        "classify product assets only",
    )
    require(
        origin in ORIGINS and form in FORMS and match in MATCHES and use in USES,
        "record origin, form, match and use together",
    )
    require(
        (origin == "owner") == source.startswith("self_photos/"),
        "check ownership and intake category",
    )
    fields = sorted(set(trust or []))
    require(
        set(fields) <= VISIBLE
        and set(fields) <= row["facts"].keys()
        and not set(fields).intersection(row["uncertain"]),
        "trust only observed visible attributes",
    )
    require(
        use == "layout"
        or (
            origin != "unknown"
            and form != "unknown"
            and (
                match == "exact"
                or (match == "variant" and use == "detail" and set(fields) <= SHARED)
            )
        ),
        "use an exact product or only verified shared structure of a variant",
    )
    return {"origin": origin, "form": form, "match": match, "use": use, "trust": fields}


def collect(root, hashes, rights):
    path = root / NOTES
    if not path.exists():
        return {}
    sources = {}
    for row in read(path)["images"]:
        source = row["source"]
        key = source.get("key")
        if (
            not row.get("classification")
            or source["type"] != "asset"
            or key not in hashes
            or hashes[key] != row["sha256"]
            or rights.get(key, {}).get("blocked")
        ):
            continue
        spec = classification(key, row, **row["classification"])
        observed = {
            k: v
            for k, v in unique(row["facts"]).items()
            if k in INDEPENDENT or k == COUNT
        }
        sources[key] = {
            **({"observed": observed} if observed else {}),
            **spec,
            "values": {k: row["facts"][k] for k in spec["trust"]},
            "uncertain": row["uncertain"],
        }
    return sources


def compare(sources, facts, *, include_observed=False):
    """Return disputed fields and the files involved, without interpreting prose."""
    values = {}
    for key, src in sources.items():
        if src["use"] == "layout":
            continue
        compared = dict(src["values"])
        if include_observed and src["match"] == "exact":
            compared.update(src.get("observed", {}))
        for field, value in compared.items():
            values.setdefault(field, {})[key] = value
    conflicts = {}
    for field, items in values.items():
        if field in facts:
            items["product_record"] = facts[field]
        if len({normalized(v) for v in items.values()}) > 1:
            conflicts[field] = items
    return conflicts


def report(root, *, full=False):
    """Summarize the last scan, using only small local records."""
    manifest = read(root / "analysis/asset_manifest.json")
    hashes = {
        k: r["sha256"]
        for k, r in manifest["files"].items()
        if k.startswith(("self_photos/", "supplier_photos/")) and "error" not in r
    }
    rights = read(root / "rights.json")
    sources = collect(root, hashes, rights)
    confirmed = read(root / "input/product_info.json")["confirmed"]
    photos = {
        k: r["value"]
        for k, r in read(root / "analysis/product_identity.json")["facts"].items()
        if r["source"] == "photo"
        and r.get("asset") in hashes
        and not rights.get(r["asset"], {}).get("blocked")
    }
    changes = root / "analysis/feature_updates.json"
    facts, disputes = resolve(
        confirmed, photos, read(changes) if changes.exists() else {}
    )
    conflicts = compare(sources, facts, include_observed=True)
    for k, values in disputes.items():
        conflicts.setdefault(k, {}).update(values)
    ready = [
        k for k, src in sources.items() if src["use"] == "product" and src["trust"]
    ]
    modes = (
        {
            src["origin"] == "owner"
            for src in sources.values()
            if src["use"] != "layout" and src["trust"]
        }
        if ready
        else set()
    )
    mode = (
        "mixed"
        if len(modes) == 2
        else "own"
        if True in modes
        else "reference_only"
        if ready
        else "pending"
    )
    return {
        "mode": mode,
        "basis": "last scan",
        "sources": sources if full else len(sources),
        "primary": ready,
        "uncertain": sorted({k for src in sources.values() for k in src["uncertain"]}),
        "unclassified": [
            k
            for k in hashes
            if k not in sources and not rights.get(k, {}).get("blocked")
        ],
        "conflicts": conflicts if full else {k: list(v) for k, v in conflicts.items()},
        "submitted": False,
    }


def primary_sources(state):
    sources = state.get("sources", {})
    keys = [
        k
        for k in state["hashes"]
        if k.startswith(("self_photos/", "supplier_photos/"))
        and not state["rights"].get(k, {}).get("blocked")
        and (
            k.startswith("self_photos/")
            if k not in sources
            else sources[k]["use"] == "product" and sources[k]["trust"]
        )
    ]
    return [k for k in keys if k.startswith("self_photos/")] or keys


def allowed_fields(state, key):
    src = state.get("sources", {}).get(key)
    if not src:
        return []
    return [
        k
        for k in src["trust"]
        if k not in state.get("updates", {})
        or (
            state["updates"][k]["status"] == "confirmed"
            and normalized(state["updates"][k]["value"]) == normalized(src["values"][k])
        )
    ]


def check_sources(state, row):
    pending = set(state.get("disputes", {})) - {
        k for k, v in state.get("updates", {}).items() if v["source"] == "user"
    }
    require(
        not pending, "resolve conflicting product facts: " + ", ".join(sorted(pending))
    )
    sources = state.get("sources", {})
    for key in [row["source"], *row["roles"]]:
        if key not in sources:
            require(
                not (key.startswith("supplier_photos/") and "use_product_pilot" in row),
                "classify the supplier or third-party image before use",
            )
            continue
        src = sources[key]
        require(
            src["use"] == "product"
            or (key != row["source"] and src["use"] == "detail"),
            "source not approved for this role",
        )
        require(
            allowed_fields(state, key)
            or (
                src["origin"] == "owner"
                and src["match"] == "exact"
                and src["form"] == "original"
                and src["trust"]
            ),
            "review visible attributes for this source",
        )
    # Check against all trusted views, including those outside this request.
    if sources:
        facts = state["facts"]
        conflicts = compare(sources, facts)
        for key in [row["source"], *row["roles"]]:
            if key not in sources:
                continue
            src = sources[key]
            for field in set(allowed_fields(state, key)).intersection(conflicts):
                value = src["values"][field]
                if field in facts:
                    require(
                        normalized(value) == normalized(facts[field]),
                        "review conflicting attributes with source-report",
                    )
                else:
                    # Trust an undisputed original over an inconsistent supplier reference.
                    originals = {
                        normalized(other["values"][field])
                        for other in sources.values()
                        if other["origin"] == "owner"
                        and other["match"] == "exact"
                        and other["form"] == "original"
                        and other["use"] != "layout"
                        and field in other["values"]
                    }
                    require(
                        originals == {normalized(value)},
                        "review conflicting attributes with source-report",
                    )


def guidance(state, row):
    lines = []
    for i, key in enumerate(
        [row["source"], *row["roles"]], 2 if row.get("revision") else 1
    ):
        src = state.get("sources", {}).get(key)
        if not src or (
            src["origin"] == "owner"
            and src["match"] == "exact"
            and src["form"] == "original"
        ):
            continue
        fields = ", ".join(allowed_fields(state, key))
        if src["match"] == "variant":
            lines.append(
                f"Image {i} shows a different variant. Never transfer its color, size, print or finish."
            )
        lines.append(
            f"Image {i} is a product reference ({src['form']}). Use only its visible {fields}. "
            "Do not infer specifications, included items or claims. Ignore scenery, overlays, "
            "retouching and unrelated props. Verified facts and original owner photos take priority."
        )
    return "\n".join(lines)
