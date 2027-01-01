"""Same-shot revisions. Keep a fixed edit source and merge corrections by attribute."""

import re

from project import digest, job, read, require, save, sha

FIELD = re.compile(r"[a-z][a-z0-9_.-]{0,63}")


def stage_licensed(root, slot):
    """Bind a previously recorded grant without editing source rights or the ledger."""
    from providers.live import profile

    state, row = job(root, slot)
    grant = read(root / "analysis/licensed_edits.json")[slot]
    require(not row.get("edit_mask"), "cannot replace a masked edit target")
    require(
        not row.get("use_style") and not row.get("use_product_pilot"),
        "disable pilot upload explicitly for a licensed edit",
    )
    _, spec = profile("gpt_image")
    row["revision"] = {
        "asset": grant["asset"],
        "grant_hash": digest(grant),
        "keep": grant["keep"],
        "changes": grant["changes"],
    }
    target = licensed_source(root, slot, row, state, spec["base_url"], spec["model"])
    edit_prompt(row)
    path = root / "analysis/image_plan.json"
    plan = read(path)
    if plan["shots"][slot] != row:
        save(path.with_name("previous-" + digest(plan)[:16] + ".json"), plan)
        plan["shots"][slot] = row
        save(path, plan)
    return {"slot": slot, "edit_source": target, "submitted": False}


def licensed_source(root, slot, row, state, origin, model):
    """A per-shot grant for an edit target only, never a product reference."""
    rev = row["revision"]
    key = rev["asset"]
    grants = read(root / "analysis/licensed_edits.json")
    grant = grants.get(slot, {})
    require(
        isinstance(key, str)
        and key.startswith(("competitor_refs/", "supplier_photos/"))
        and key in state["hashes"]
        and not state["rights"].get(key, {}).get("blocked")
        and grant.get("asset") == key
        and grant.get("sha256") == state["hashes"][key]
        and grant.get("slot") == slot
        and grant.get("upload_to") == origin
        and grant.get("model") == model
        and grant.get("commercial_edit") is True
        and grant.get("upload_approved") is True
        and isinstance(grant.get("evidence"), str)
        and grant["evidence"].strip()
        and isinstance(rev["changes"], dict)
        and all(
            isinstance(k, str)
            and FIELD.fullmatch(k)
            and isinstance(v, str)
            and v.strip()
            for k, v in rev["changes"].items()
        )
        and isinstance(rev["keep"], list)
        and all(isinstance(v, str) and v.strip() for v in rev["keep"])
        and grant.get("artwork") == row.get("artwork")
        and grant.get("changes") == rev["changes"]
        and grant.get("keep") == rev["keep"]
        and grant.get("photos") == [row["source"], *row["roles"]]
        and all(k.startswith("self_photos/") for k in grant["photos"])
        and 1 <= len(grant["photos"]) <= 2
        and row.get("use_product_pilot") is False
        and row.get("use_style") is False
        and not row.get("edit_mask")
        and not rev.get("token")
        and rev["grant_hash"] == digest(grant),
        "confirm a single licensed edit with exact target, photos, changes, model and relay",
    )
    path = root / "input" / key
    require(
        path.resolve() == root.resolve() / "input" / key
        and path.stat().st_nlink == 1
        and sha(path) == grant["sha256"],
        "licensed edit target changed",
    )
    return {
        "asset": key,
        "file": "input/" + key,
        "sha256": grant["sha256"],
        "grant_hash": rev["grant_hash"],
    }


def edit_source(root, slot, row, origin):
    revision = row["revision"]
    token = revision["token"]
    require(re.fullmatch("[a-f0-9]{64}", token), "invalid edit source")
    record = read(root / "logs/live.json")[token]
    from recovery import optional

    require(
        optional(root, "analysis/decisions.json").get(token, {}).get("verdict")
        in (None, "pass"),
        "choose a stable edit source",
    )
    require(
        token not in optional(root, "analysis/feature_review.json"),
        "review corrected facts before editing",
    )
    source_slot = record["slot"]
    require(source_slot in (slot, slot + "~2", slot + "~3"), "different shot")
    file = f"candidates/live/{source_slot}-{token}.png"
    path = root / file
    require(
        record["status"] == "candidate"
        and record.get("protected_pixels_match") is not False
        and record.get("references")
        and record["file"] == file
        and record["size"] == row["size"]
        and record.get("ratio", "1:1") == row.get("ratio", "1:1")
        and record.get("focus", [0.5, 0.5]) == row.get("focus", [0.5, 0.5]),
        "edit requires a matching product candidate and framing",
    )
    require(
        path.is_file()
        and path.resolve() == root.resolve() / file
        and path.stat().st_nlink == 1
        and sha(path) == record["sha256"] == revision["sha256"],
        "edit source changed",
    )
    require(
        origin and origin == revision["upload_to"] == record["origin"],
        "edit source upload not authorized for this origin",
    )
    require(
        row["route"] in ("C", "D") and len(row["roles"]) <= 1,
        "retain one or two original product photos for editing",
    )
    return {"token": token, "sha256": record["sha256"], "file": file}


def revise(
    root,
    slot,
    changes,
    *,
    base=None,
    upload_to=None,
    keep=(),
    drop=(),
    hard_mask=None,
    clear_mask=False,
    only=False,
):
    """Stage an edit locally. This never submits or grants production approval."""
    _, row = job(root, slot)
    previous = row.get("revision", {})
    if "asset" in previous:
        require(base, "record a new licensed edit grant or select a candidate")
        previous = {}
    current = dict(previous)
    if base is not None and base != previous.get("token"):
        require(upload_to, "confirm upload destination for this edit source")
        record = read(root / "logs/live.json")[base]
        current.update(token=base, sha256=record["sha256"], upload_to=upload_to)
        if row.get("edit_mask", {}).get("target_sha256") != record["sha256"]:
            require(
                not row.get("edit_mask") or hard_mask or clear_mask,
                "confirm a replacement mask or explicitly clear the old mask",
            )
            row.pop("edit_mask", None)
        # An explicit rollback restores that candidate's own correction set.
        if previous or record.get("corrections") or record.get("preserve"):
            previous = {
                "changes": record.get("corrections", {}),
                "keep": record.get("preserve", []),
                "retired": record.get("retired", []),
            }
    require(current.get("token"), "select a base candidate for the first edit")
    require(not upload_to or upload_to == current["upload_to"], "changed destination")
    edits = dict(previous.get("changes", {}))
    if only:
        require(
            base and changes and not drop,
            "use --only with --base and --change, without --drop",
        )
        # Changes already visible on the selected base must not be requested again.
        drop = list(edits)
    for key in drop:
        require(key in edits, "unknown correction")
        del edits[key]
    for key, value in changes:
        require(
            FIELD.fullmatch(key) and value.strip(),
            "use a stable field and a specific correction",
        )
        edits[key] = value.strip()
    require(edits, "no corrections")
    current.update(
        changes=edits,
        keep=list(dict.fromkeys([*previous.get("keep", []), *keep])),
        retired=sorted((set(previous.get("retired", [])) | set(drop)) - set(edits)),
    )
    row["revision"] = current
    edit_source(root, slot, row, current["upload_to"])
    require(not (hard_mask and clear_mask), "choose one mask operation")
    if clear_mask:
        row.pop("edit_mask", None)
    if hard_mask:
        from providers.masks import mask_path

        require(base and upload_to, "confirm mask target and upload destination")
        row["edit_mask"] = {
            "file": hard_mask,
            "mode": "gemini_hard",
            "sha256": sha(mask_path(root, hard_mask)),
            "target_sha256": current["sha256"],
            "upload_to": upload_to,
        }
    plan = root / "analysis/image_plan.json"
    data = read(plan)
    if data["shots"][slot] != row:
        save(plan.with_name("previous-" + digest(data)[:16] + ".json"), data)
        data["shots"][slot] = row
        save(plan, data)
    result = {"slot": slot, "revision": current, "submitted": False}
    if row.get("edit_mask"):
        result["edit_mask"] = row["edit_mask"]
    return result


def edit_prompt(row):
    revision = row["revision"]
    changes = revision["changes"]
    require(
        changes
        and all(
            FIELD.fullmatch(k) and isinstance(v, str) and v.strip()
            for k, v in changes.items()
        ),
        "incomplete edit instructions",
    )
    lines = [
        "Edit image 1 in place. Return one complete image with the same framing.",
        "Change only the listed attributes. Preserve all other regions, camera, background, object positions, silhouettes, spacing, typography and lighting unless explicitly changed below.",
        "Images 2 onward are original product photos for physical accuracy only. Do not copy their backgrounds or composition.",
    ]
    if "use_product_pilot" in row:
        lines[-1] = (
            "Image 2 is product evidence. Image 3 is the approved pilot. "
            "Keep image 1 as the edit target."
            if row.get("_anchor_index")
            else "The following product references guide physical accuracy only."
        )
    if row.get("_anchor_index") and not row.get("use_product_pilot"):
        lines[-1] = (
            "Image 2 is the original product photo for physical accuracy. "
            "Image 3 is the approved series style only. Neither replaces image 1 as the edit target."
        )
    if revision.get("keep"):
        lines.append(
            "Keep unchanged except where explicitly corrected: "
            + " | ".join(revision["keep"])
        )
    if row.get("edit_mask", {}).get("mode") == "gemini_hard":
        lines.append(
            "The last image is a binary mask, not a photographic reference. "
            "Edit only white pixels. Keep every black-masked pixel exactly unchanged."
        )
    elif row.get("edit_mask"):
        lines.append(
            "Restrict changes to transparent mask regions. Preserve opaque areas."
        )
    lines.extend(f"Correct {key}: {value}" for key, value in sorted(changes.items()))
    if row.get("approved_labels"):
        lines.append("Exact approved labels: " + " | ".join(row["approved_labels"]))
    if row["kind"] in ("main", "white"):
        lines.append("Only the included product on pure white. No props or added text.")
    if "asset" in revision:
        lines.append(
            "Product photographs control the replacement artwork. Add no other text or watermark."
        )
    else:
        lines.append(
            "Preserve existing product markings. Add no other text or watermark."
        )
    return "\n".join(lines)


def restore(root, token):
    """Select a prior version locally. Do not alter fees, approval or the ledger."""
    from recovery import candidate, optional

    record = read(root / "logs/live.json")[token]
    candidate(root, token, record)
    require(
        record.get("protected_pixels_match") is not False, "protected pixels changed"
    )
    require(
        token not in optional(root, "analysis/feature_review.json"),
        "review corrected facts before restoring",
    )
    slot = record["slot"].split("~")[0]
    decisions = optional(root, "analysis/decisions.json")
    review = decisions.get(token, {})
    require(
        review.get("verdict") not in ("regression", "revise"),
        "rejected candidate; choose a verified base or redesign from originals",
    )
    plan_file = root / "analysis/image_plan.json"
    plan = read(plan_file)
    snap = optional(root, "reports/recipes/" + token + ".json")
    if "recipe_hash" in record:
        require(digest(snap) == record["recipe_hash"], "saved recipe changed")
    selected = optional(root, "analysis/working_versions.json")
    selected[slot] = {"token": token, "sha256": record["sha256"]}
    restored = False
    if (
        snap
        and snap["profile"] == plan["profile"]
        and snap["shot"]["kind"] == plan["shots"][slot]["kind"]
    ):
        save(plan_file.with_name("previous-" + digest(plan)[:16] + ".json"), plan)
        plan["shots"][slot] = snap["shot"]
        save(plan_file, plan)
        restored = True
    save(root / "analysis/working_versions.json", selected)
    return {
        "slot": slot,
        "token": token,
        "recipe_restored": restored,
        "submitted": False,
    }
