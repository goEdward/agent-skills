"""Offline review previews and recoverable progress, independent of generation."""

import io
import re
from pathlib import Path

from PIL import Image
from project import config, digest, picture, read, require, save, sha, valid_slot

MAX_BATCH = 2


def optional(root, path):
    f = root / path
    return read(f) if f.is_file() else {}


def candidate(root, token, record):
    require(re.fullmatch("[a-f0-9]{64}", token), "invalid candidate token")
    slot = record["slot"]
    valid_slot(slot.split("~")[0])
    require(re.fullmatch(r"[^~]+(~[23])?", slot), "invalid candidate variant")
    rel = f"candidates/live/{slot}-{token}.png"
    f = root / rel
    require(
        record["status"] == "candidate"
        and record["file"] == rel
        and f.resolve() == root.resolve() / rel
        and f.is_file()
        and f.stat().st_nlink == 1
        and sha(f) == record["sha256"],
        "missing or modified candidate",
    )
    return f


def image_source(root, key):
    if key == "overview":
        overview = root / "reports/collection/overview.jpg"
        require(
            overview.is_file()
            and overview.resolve()
            == root.resolve() / "reports/collection/overview.jpg",
            "run board first",
        )
        return overview, 1200
    files = optional(root, "analysis/asset_manifest.json").get("files", {})
    if key in files:
        require(
            len(Path(key).parts) == 2
            and Path(key).name not in (".", "..")
            and key.split("/")[0]
            in ("competitor_refs", "self_photos", "supplier_photos"),
            "invalid asset",
        )
        file = root / "input" / key
        require(
            file.resolve() == root.resolve() / "input" / key
            and sha(file) == files[key]["sha256"],
            "asset changed",
        )
        return file, 1200 if key.startswith("competitor_refs/") else 1600
    entries = optional(root, "logs/live.json")
    if key not in entries:
        valid_slot(key)
        matches = [
            t
            for t, r in entries.items()
            if r["slot"].split("~")[0] == key and r["status"] == "candidate"
        ]
        require(matches, "no candidate for slot")
        working = optional(root, "analysis/working_versions.json").get(key, {})
        key = working.get("token") if working.get("token") in matches else matches[-1]
    return candidate(root, key, entries[key]), 1600


def review_jpeg(canvas, maximum=500_000, quality=92):
    """Resize from the same original at each step, avoiding serial JPEG losses."""
    edge = max(canvas.size)
    while True:
        image = canvas.copy()
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=quality, subsampling=0)
        if buf.tell() <= maximum:
            return buf.getvalue()
        require(edge > 1, "preview cannot fit budget")
        edge = max(1, int(edge * min(0.94, (maximum / buf.tell()) ** 0.5)))


def render_preview(file, edge, maximum, crop, detail, native):
    im = picture(file)
    if (
        file.name == "overview.jpg"
        and file.parent.name == "collection"
        and not (native or crop)
        and max(im.size) <= edge
        and file.stat().st_size <= maximum
    ):
        return file.read_bytes(), "jpg", list(im.size)
    if crop:
        x, y, r, b = crop
        require(
            0 <= x < r <= im.width and 0 <= y < b <= im.height, "invalid pixel crop"
        )
        im = im.crop(tuple(crop))
    if not native:
        im.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", im.size, "white")
    canvas.paste(im, mask=im.getchannel("A"))
    # Favor a lossless crop or small original. A native review must never silently resize.
    if native or detail or crop or file.stat().st_size <= maximum:
        buf = io.BytesIO()
        canvas.save(buf, "PNG")
        if buf.tell() <= maximum:
            return buf.getvalue(), "png", list(canvas.size)
        require(not native, "native preview too large; crop a smaller region")
    payload = review_jpeg(canvas, maximum, 95 if detail or crop else 92)
    with Image.open(io.BytesIO(payload)) as result:
        return payload, "jpg", list(result.size)


def preview(root, keys, crop=None, repeat=False, detail=False, native=False):
    from preview_budget import issue

    require(
        0 < len(keys) <= MAX_BATCH and (not (crop or native) or len(keys) == 1),
        "preview one crop/native image or up to two files",
    )
    folder = root / "reports/preview"
    folder.mkdir(parents=True, exist_ok=True)
    history = optional(root, "reports/preview/index.json")
    candidates = []
    for key in keys:
        file, edge = image_source(root, key)
        maximum = 300_000 if edge == 1200 else 500_000
        if detail or crop:
            edge, maximum = 2000, 800_000
        if native:
            edge, maximum = None, 3_000_000
        stamp = digest(["review-v2", sha(file), edge, crop, maximum, detail])
        record = history.get(stamp, {})
        out = folder / (stamp + (".png" if record.get("format") == "png" else ".jpg"))
        require(not out.is_symlink(), "invalid preview file")
        if not (
            out.is_file()
            and out.stat().st_nlink == 1
            and out.stat().st_size == record.get("bytes")
            and record.get("file") == out.relative_to(root).as_posix()
            and sha(out) == record.get("sha256")
        ):
            payload, ext, size = render_preview(
                file, edge, maximum, crop, detail, native
            )
            out = folder / (stamp + "." + ext)
            require(
                not out.is_symlink() and (not out.exists() or out.stat().st_nlink == 1),
                "invalid preview file",
            )
            out.write_bytes(payload)
            record = {
                "file": out.relative_to(root).as_posix(),
                "bytes": len(payload),
                "sha256": sha(out),
                "format": ext,
                "size": size,
            }
            history[stamp] = record
        candidates.append(
            dict(record, input=key, source=file.relative_to(root).as_posix())
        )
    save(folder / "index.json", history)
    return issue(root, candidates, repeat)


def resume(root):
    plan = optional(root, "analysis/image_plan.json")
    entries = optional(root, "logs/live.json")
    approvals = optional(root, "analysis/series_reviews.json")
    checks = optional(root, "analysis/decisions.json")
    state = optional(root, "state.json")
    history = {}
    unknown = []
    damaged = []
    for token, r in entries.items():
        slot = r.get("slot", "unknown").split("~")[0]
        if r.get("status") != "candidate":
            unknown.append(
                {
                    "slot": slot,
                    "token": token,
                    "reserved": bool(
                        r.get("reserved_for_switch") or r.get("acknowledged_charge")
                    ),
                }
            )
            continue
        try:
            candidate(root, token, r)
        except (KeyError, ValueError, OSError):
            damaged.append(token)
            continue
        opinion = checks.get(token, {})
        status = (
            opinion.get("verdict", "review")
            if opinion.get("sha256") == r.get("sha256")
            else "review"
        )
        history.setdefault(slot, []).append(
            {
                "token": token,
                "status": status,
                "file": r["file"],
                "base": r.get("edit_source", {}).get("token"),
                "anchor": r.get("visual_anchor", {}).get("token"),
                "changes": r.get("corrections", {}),
                "keep": r.get("preserve", []),
            }
        )
    pilots = {}
    for token, review in approvals.items():
        r = entries.get(token, {})
        if (
            review.get("approved") is True
            and r
            and r.get("sha256") == review.get("sha256")
            and token not in damaged
            and r.get("status") == "candidate"
            and checks.get(token, {}).get("verdict") in (None, "pass")
        ):
            pilots[r["slot"]] = {
                "token": token,
                "group": review.get("anchor_for"),
                "upload_recorded": bool(review.get("upload_to")),
            }
    slots = {}
    working = optional(root, "analysis/working_versions.json")
    for key, row in plan.get("shots", {}).items():
        versions = history.get(key, [])
        latest = versions[-1] if versions else {}
        good = [v["token"] for v in versions if v["status"] == "pass"]
        status = latest.get("status", "not_generated")
        if (
            pilots.get(key, {}).get("token") == latest.get("token")
            and latest
            and status == "review"
        ):
            status = "approved"
        current = working.get(key, {}).get("token")
        if not any(
            v["token"] == current and v["status"] not in ("regression", "revise")
            for v in versions
        ):
            current = None
        if status == "regression":
            status = "restored" if current else ("restore" if good else "revise")
        slots[key] = {
            "current": current,
            "kind": row["kind"],
            "status": status,
            "latest": latest.get("token"),
            "best": good[-1] if good else None,
            "versions": len(versions),
        }
    review = [k for k, v in slots.items() if v["status"] == "review"]
    missing = [k for k, v in slots.items() if not v["versions"]]
    next_action = (
        "show existing candidates for user selection"
        if review
        else "check ledger and files"
        if damaged or any(not r["reserved"] for r in unknown)
        else "review revisions"
        if any(v["status"] in ("restore", "revise", "restored") for v in slots.values())
        else "check approval before generation"
        if missing
        else "check user selection"
        if slots
        else "inspect inputs"
    )
    from preview_budget import usage as preview_usage
    from providers.live import directions
    from providers.preflight import pilot_for
    from providers.task import usage

    task = usage(root)
    planned = sum(len(directions(row)) for row in plan.get("shots", {}).values())
    summary = {
        "preview_budget": preview_usage(root),
        "first_pass": {
            "planned": planned,
            "suggested_total": planned,
            "optional_with_two_shared_revisions": planned + 2,
        }
        if not task["used"] and planned
        else None,
        "task": task,
        "working": working,
        "unanchored": [
            key
            for key, versions in history.items()
            if key in slots
            and key != pilot_for(plan, key)
            and not versions[-1]["anchor"]
        ],
        "sku": root.name,
        "requests": len(entries),
        "cost": None if entries else 0,
        "budget": config(root)["budget"]["max_images_per_task"],
        "pilots": pilots,
        "slots": slots,
        "unknown": unknown,
        "damaged": damaged,
        "next": next_action,
        "review": review,
        "without_candidate": missing,
        "command_seconds": state.get("command_seconds", {}),
    }
    save(
        root / "reports/resume.json",
        {
            **summary,
            "history": history,
            "user_packages": [read(p) for p in (root / "reports").glob("selection-*.json")],
            "decisions": checks,
            "selections": [read(p) for p in (root / "reports").glob("choice-*.json")],
            "plan": plan,
            "original_facts": optional(root, "analysis/product_identity.json").get(
                "facts", {}
            ),
            "updates": optional(root, "analysis/feature_updates.json"),
            "collection": optional(root, "reports/collection/result.json"),
        },
    )
    return summary


def decide(root, token, verdict, evidence, regressions=()):
    require(
        verdict in ("pass", "revise", "regression") and evidence.strip(),
        "record visual evidence",
    )
    entries = read(root / "logs/live.json")
    record = entries[token]
    candidate(root, token, record)
    checks = optional(root, "analysis/decisions.json")
    prior = [
        t
        for t, r in entries.items()
        if r["slot"] == record["slot"]
        and t != token
        and checks.get(t, {}).get("verdict") == "pass"
        and checks[t]["sha256"] == r.get("sha256")
    ]
    old = next(
        (t for t in reversed(prior) if entries[t].get("status") == "candidate"), None
    )
    if regressions or record.get("protected_pixels_match") is False:
        verdict = "regression"
    if old is None and verdict == "regression":
        for t, approval in optional(root, "analysis/series_reviews.json").items():
            entry = entries.get(t, {})
            if (
                t != token
                and entry.get("slot") == record["slot"]
                and approval.get("approved") is True
                and checks.get(t, {}).get("verdict") in (None, "pass")
                and entry.get("sha256") == approval.get("sha256")
            ):
                old = t
    if old:
        candidate(root, old, entries[old])
    missing = (
        set(entries[old].get("corrections", {})) - set(record.get("corrections", {}))
        if old
        else set()
    )
    missing -= set(record.get("retired", []))
    require(
        not (missing and verdict == "pass"),
        "earlier correction omitted; verify or explicitly retire it",
    )
    save(root / "reports" / ("decisions-" + digest(checks)[:16] + ".json"), checks)
    checks[token] = {
        "sha256": record["sha256"],
        "verdict": verdict,
        "evidence": evidence,
        "regressions": list(regressions),
        "omitted": sorted(missing),
    }
    save(root / "analysis/decisions.json", checks)
    if verdict == "pass":
        selected = optional(root, "analysis/working_versions.json")
        selected[record["slot"].split("~")[0]] = {
            "token": token,
            "sha256": record["sha256"],
        }
        save(root / "analysis/working_versions.json", selected)
    else:
        selected = optional(root, "analysis/working_versions.json")
        base_slot = record["slot"].split("~")[0]
        if selected.get(base_slot, {}).get("token") == token:
            del selected[base_slot]
            save(root / "analysis/working_versions.json", selected)
    if verdict == "regression" and old:
        # Only move the local working choice, never approve or send a replacement.
        from revisions import restore

        restore(root, old)
    return {
        "verdict": verdict,
        "restore": old if verdict == "regression" else None,
        "omitted": sorted(missing),
    }
