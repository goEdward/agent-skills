"""SKU-wide corrections, tracked separately from shot-specific editing instructions."""

from project import digest, read, require, save, sha
from revisions import FIELD

CORE = (
    "shape",
    "width",
    "height",
    "length",
    "depth",
    "dimensions",
    "size",
    "aspect",
    "material",
    "color",
    "texture",
    "component_count",
    "print_direction",
    "side_finishes",
    "construction",
)

IDENTITY = CORE + (
    "count",
    "quantity",
    "connections",
    "components",
    "holes",
    "print",
    "text",
    "markings",
    "contour",
    "thickness",
    "structure",
    "reflectance",
    "ports",
    "openings",
    "buttons",
    "logo",
    "package",
    "accessories",
)


def affects(row, key):
    """Unscoped designs are conservative. Never filter core identity attributes."""
    keys = row.get("fact_keys")
    require(keys is None or isinstance(keys, list), "fact_keys must be a list")
    return (
        key.split(".", 1)[0] in IDENTITY
        or keys is None
        or not row.get("art_direction")
        or key in keys
        or key in row.get("revision", {}).get("changes", {})
        or bool(row.get("approved_labels"))
    )


def relevant(root, row):
    path = root / "analysis/feature_updates.json"
    updates = read(path) if path.exists() else {}
    return {k: v for k, v in updates.items() if affects(row, k)}


def impact(root, plan, key):
    from recovery import optional

    shots = [k for k, row in plan["shots"].items() if affects(row, key)]
    affected = {}
    for token, entry in optional(root, "logs/live.json").items():
        if entry.get("status") != "candidate":
            continue
        slot = entry["slot"].split("~")[0]
        if slot not in shots and slot in plan["shots"]:
            # A previous version may have used different facts. Read only its
            # small design record, never the image, payload or rendered prompt.
            saved = optional(root, "reports/recipes/" + token + ".json")
            if (
                entry.get("recipe_hash") == digest(saved)
                and saved.get("token") == token
                and not affects(saved["shot"], key)
            ):
                continue
        affected[token] = slot
    return shots, affected


def update(root, key, value, status, evidence, source):
    require(
        FIELD.fullmatch(key) and status in ("confirmed", "approximate", "unknown"),
        "invalid feature",
    )
    require(
        source in ("user", "photo") and evidence.strip() and value.strip(),
        "record evidence for the feature",
    )
    if source == "photo":
        files = read(root / "analysis/asset_manifest.json")["files"]
        require(
            evidence.startswith("self_photos/")
            and evidence in files
            and sha(root / "input" / evidence) == files[evidence]["sha256"],
            "use an actual photo key",
        )
    a = root / "analysis"
    f = a / "feature_updates.json"
    data = read(f) if f.exists() else {}
    row = {
        "value": value.strip(),
        "status": status,
        "source": source,
        "evidence": evidence,
    }
    if source == "photo":
        row["sha256"] = files[evidence]["sha256"]
    if data.get(key) == row:
        return {"changed": False}
    if source == "photo":
        from source_review import check_photo, collect

        rights = read(root / "rights.json")
        sources = collect(root, {evidence: row["sha256"]}, rights)
        check_photo(sources, rights, evidence, key)
        prior = data.get(key) or read(a / "product_identity.json")["facts"].get(key, {})
        require(
            (prior.get("source") != "user" or prior.get("status") == "unknown")
            and (
                key in data
                or key not in read(root / "input/product_info.json")["confirmed"]
            ),
            "photo conflicts with user evidence; confirm before replacing",
        )
    plan = (
        read(a / "image_plan.json")
        if (a / "image_plan.json").exists()
        else {"shots": {}}
    )
    shots, affected = impact(root, plan, key)
    save(a / ("features-" + digest(data)[:16] + ".json"), data)
    data[key] = row
    save(f, data)
    report = a / "feature_review.json"
    pending = read(report) if report.exists() else {}
    for token, slot in affected.items():
        pending.setdefault(token, {"slot": slot, "fields": {}})["fields"][key] = digest(
            row
        )
    save(report, pending)
    return {
        "changed": True,
        "check_shots": shots,
        "candidates_to_review": len(affected),
        "details": "analysis/feature_review.json",
        "recheck_prompts_and_approval": True,
    }


def apply(root, state, shot):
    path = root / "analysis/feature_updates.json"
    if not path.exists():
        return state
    updates = relevant(root, shot)
    facts = state["facts"].copy()
    for key, row in updates.items():
        if row["source"] == "photo":
            require(
                row["sha256"] == state["hashes"].get(row["evidence"]),
                "stale photo correction",
            )
            from source_review import check_photo

            check_photo(state.get("sources", {}), state["rights"], row["evidence"], key)
        facts.pop(key, None)
        if row["status"] == "confirmed":
            facts[key] = row["value"]
    return dict(state, facts=facts, updates=updates)


def instructions(state):
    lines = []
    for k, r in state.get("updates", {}).items():
        if r["status"] == "unknown":
            lines.append(
                f"{k}: unverified. Do not invent, label or imply an exact value."
            )
        elif r["status"] == "approximate":
            lines.append(
                f"{k}: approximately {r['value']}. Never enforce a fixed count, exact cycle or numerical claim."
            )
        else:
            lines.append(f"{k}: {r['value']}")
    return (
        (
            "\nCurrent product corrections override earlier descriptions:\n"
            + "\n".join(lines)
        )
        if lines
        else ""
    )
