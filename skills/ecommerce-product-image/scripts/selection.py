"""Verify new candidate receipts locally. Legacy recipes need request reconstruction."""

from features import relevant
from project import config, digest, job, read, require, save, sha
from providers.preflight import pilot_for
from recovery import candidate, optional


def recipe(root, plan, slot, token, info):
    shot = plan["shots"][slot]
    cfg = config(root)
    return {
        "token": token,
        "inputs": {
            k: info.get(k)
            for k in (
                "slot",
                "references",
                "pilot_review",
                "visual_anchor",
                "edit_source",
                "edit_mask",
                "artwork",
                "finished",
            )
            if k not in ("artwork", "finished") or k in info
        },
        "shot": shot,
        "profile": plan["profile"],
        "presentation": [
            cfg["market"],
            cfg["language"],
            cfg.get("display_units", "auto"),
        ],
        "facts": digest(relevant(root, shot)),
        "pilot": pilot_for(plan, slot),
    }


def eligible(root, token, entry):
    decision = optional(root, "analysis/decisions.json").get(token)
    require(
        entry.get("references")
        and entry.get("protected_pixels_match") is not False
        and (
            not decision
            or (
                decision.get("verdict") == "pass"
                and decision.get("sha256") == entry["sha256"]
            )
        ),
        "rejected candidate or protected pixels changed",
    )
    require(
        token not in optional(root, "analysis/feature_review.json"),
        "check corrected facts for this candidate",
    )


def verify_selection(root, token, entries, plan, cache):
    """Match the recorded shot, current evidence, file hashes and local decisions."""
    entry = entries[token]

    def checked(key):
        if ("candidate", key) not in cache:
            cache["candidate", key] = candidate(root, key, entries[key])
        return cache["candidate", key]

    path = checked(token)
    eligible(root, token, entry)
    slot = entry["slot"].split("~")[0]
    _, row = job(root, slot, cache=cache)
    saved = optional(root, "reports/recipes/" + token + ".json")
    current = recipe(root, plan, slot, token, entry)
    require(
        entry["size"] == row["size"]
        and saved.get("shot") == row
        and saved.get("profile") == plan["profile"],
        "selection no longer matches plan or lacks a saved recipe",
    )
    if "recipe_hash" in entry:
        require(digest(saved) == entry["recipe_hash"], "saved recipe changed")
        if saved.get("facts") != current["facts"]:
            verdict = optional(root, "analysis/decisions.json").get(token, {})
            require(verdict.get("facts") == current["facts"], "review changed facts")
            current["facts"] = saved["facts"]
        require(saved == current, "selection no longer matches plan")
    else:
        # Legacy recipes lack the binding to the actual request. Retain the old
        # verification path rather than inferring provenance from a filename.
        from providers.live import prepare, selector

        require("token" not in saved and "use_style" not in row, "missing recipe hash")
        original = prepare(root, entry["slot"], selector(entry), anchor_cache=cache)
        require(original[0] == token, "verify legacy request")
    if row.get("edit_mask"):
        from providers.masks import mask_path

        mask = row["edit_mask"]
        require(sha(mask_path(root, mask["file"])) == mask["sha256"], "mask changed")
    pilot = entry.get("visual_anchor") or entry.get("pilot_review")
    if "finished" in row:
        require(
            entry.get("finished", {}).get("binding") == digest(row["finished"])
            and not pilot,
            "approved source binding changed",
        )
    elif slot != current["pilot"]:
        require(pilot, "unconfirmed legacy selection")
    for link in (pilot, entry.get("edit_source")):
        if not link:
            continue
        if link is not pilot and "asset" in link:
            require(
                link["asset"] == row["revision"]["asset"]
                and link["grant_hash"] == row["revision"]["grant_hash"]
                and link["file"] == "input/" + link["asset"]
                and sha(root / link["file"]) == link["sha256"],
                "licensed edit target changed",
            )
            continue
        key = link["token"]
        ref = entries[key]
        checked(key)
        eligible(root, key, ref)
        require(link["sha256"] == ref["sha256"], "reference changed")
        if link is pilot:
            require(ref["slot"].split("~")[0] == current["pilot"], "pilot changed")
    return path


def pilot_mismatches(entries, reviews, selected=None):
    """Report old dependencies by token, keeping Listing and A+ independent."""
    active = {
        r["approved_for"]: k
        for k, r in reviews.items()
        if r.get("approved_for") and r.get("approved")
    }
    affected = {}
    for key in entries if selected is None else selected:
        entry = entries[key]
        slot = entry["slot"].split("~")[0]
        group = "aplus" if slot.startswith("A-PLUS") else "listing"
        link = entry.get("visual_anchor") or entry.get("pilot_review")
        if (
            link
            and entry.get("status") == "candidate"
            and group in active
            and link["token"] != active[group]
        ):
            affected[key] = slot
    return affected


def pilot_facts(root, shot):
    from product_facts import IDENTITY

    changes = {
        k: v for k, v in relevant(root, shot).items() if k.split(".", 1)[0] in IDENTITY
    }
    return digest(changes) if changes else None


def confirm_pilot(root, token, evidence, upload_to=None):
    """Record product acceptance independently of permission to send the photo."""
    require(evidence.strip(), "record user acceptance")
    plan = read(root / "analysis/image_plan.json")
    entries = read(root / "logs/live.json")
    row = entries[token]
    base = row["slot"].split("~")[0]
    require(base == pilot_for(plan, base), "select an actual pilot variant")
    verify_selection(root, token, entries, plan, {})
    group = "aplus" if base.startswith("A-PLUS") else "listing"
    reviews = optional(root, "analysis/series_reviews.json")
    for old in reviews.values():
        for key in ("approved_for", "anchor_for", "product_for"):
            if old.get(key) == group:
                old.pop(key)
    review = {
        "sha256": row["sha256"],
        "approved": True,
        "notes": evidence.strip(),
        "approved_for": group,
        "product_facts": pilot_facts(root, plan["shots"][base]),
    }
    remaining = [
        s
        for k, s in plan["shots"].items()
        if k != base and k.startswith("A-PLUS") == (group == "aplus")
    ]
    style = any(s.get("use_style", True) for s in remaining)
    product = any(s.get("use_product_pilot") is True for s in remaining)
    if upload_to is not None:
        require(
            upload_to and upload_to == row["origin"] and not row.get("visual_anchor"),
            "confirm original pilot and same relay",
        )
        review["upload_to"] = upload_to
        if product:
            review["product_for"] = group
        if style or ("use_product_pilot" not in plan["shots"][base] and not product):
            review["anchor_for"] = group
    reviews[token] = review
    save_path = root / "analysis/series_reviews.json"
    save(save_path, reviews)
    working = optional(root, "analysis/working_versions.json")
    working[base] = {"token": token, "sha256": row["sha256"]}
    save(root / "analysis/working_versions.json", working)
    return {
        "pilot": token,
        "group": group,
        "pilot_mismatches": pilot_mismatches(entries, {token: review}),
        "style_allowed": bool(upload_to) and style,
        "product_reuse_allowed": review.get("product_for") == group,
        "submitted": False,
    }
