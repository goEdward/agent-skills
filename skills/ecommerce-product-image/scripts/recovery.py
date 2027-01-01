"""Offline review previews and recoverable progress, independent of generation."""

import io
import re
from pathlib import Path

from PIL import Image
from project import config, digest, picture, read, require, save, sha, valid_slot

MAX_BATCH = 2
TEXTURE_EDGE = 2560


def optional(root, path):
    f = root / path
    return read(f) if f.is_file() else {}


def candidate(root, token, record, *, previous=None, verified=None):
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
        and f.stat().st_nlink == 1,
        "missing or modified candidate",
    )
    stamp = None
    if verified is not None:
        stat = f.stat()
        stamp = digest(
            [
                rel,
                record["sha256"],
                stat.st_size,
                stat.st_mtime_ns,
                stat.st_ctime_ns,
                stat.st_ino,
            ]
        )
    if not stamp or stamp != previous:
        require(sha(f) == record["sha256"], "missing or modified candidate")
    if verified is not None:
        verified[token] = stamp
    return f


def image_source(root, key, *, assets_only=False):
    if not assets_only and key == "overview":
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
            not optional(root, "rights.json").get(key, {}).get("blocked")
            and len(Path(key).parts) == 2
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
    require(not assets_only, "unknown project image key")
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


def review_jpeg(canvas, maximum=500_000, qualities=(92, 90, 88, 85), edge=None):
    """Try quality steps before reducing dimensions. Always resample the source."""
    edge = min(edge or max(canvas.size), max(canvas.size))
    optimize = True
    while True:
        image = canvas
        if max(canvas.size) > edge:
            image = canvas.copy()
            image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        for quality in qualities:
            buf = io.BytesIO()
            try:
                image.save(
                    buf, "JPEG", quality=quality, subsampling=0, optimize=optimize
                )
            except OSError:
                # Some high-entropy 4:4:4 images overflow Pillow's optimizer buffer.
                if not optimize:
                    raise
                optimize = False
                buf = io.BytesIO()
                image.save(buf, "JPEG", quality=quality, subsampling=0)
            if buf.tell() <= maximum:
                return buf.getvalue()
        require(edge > 1, "preview cannot fit budget")
        edge = max(1, int(edge * min(0.98, (maximum / buf.tell()) ** 0.5)))


def reusable_preview(file):
    """Reuse only plain JPEG/PNG files without ancillary metadata or trailers."""
    data = file.read_bytes()
    with Image.open(io.BytesIO(data)) as src:
        if src.mode not in ("RGB", "L"):
            return None
        if src.format == "PNG":
            offset = 8
            while offset + 12 <= len(data):
                kind = data[offset + 4 : offset + 8]
                offset += 12 + int.from_bytes(data[offset : offset + 4], "big")
                if kind == b"IEND" and offset == len(data):
                    return data, "png", list(src.size)
                if kind not in (b"IHDR", b"IDAT"):
                    return None
        if (
            src.format == "JPEG"
            and data.endswith(b"\xff\xd9")
            and data.count(b"\xff\xd9") == 1
            and not re.search(rb"\xff[\xe1-\xef\xfe]", data)
            and data.count(b"\xff\xe0") == len(src.applist)
            and all(
                marker == "APP0" and len(value) == 14 and value.startswith(b"JFIF\0")
                for marker, value in src.applist
            )
        ):
            return data, "jpg", list(src.size)
    return None


def render_preview(file, edge, maximum, crop, detail, native):
    im = picture(file)
    small = file.stat().st_size <= maximum
    if not (native or crop) and small and max(im.size) <= edge:
        original = reusable_preview(file)
        if original:
            return original
    if crop:
        x, y, r, b = crop
        require(
            0 <= x < r <= im.width and 0 <= y < b <= im.height, "invalid pixel crop"
        )
        im = im.crop(tuple(crop))
    if native:
        buf = io.BytesIO()
        if im.getextrema()[3] == (255, 255):
            im = im.convert("RGB")
        im.save(buf, "PNG")
        require(
            buf.tell() <= maximum, "native preview too large; crop a smaller region"
        )
        return buf.getvalue(), "png", list(im.size)
    canvas = Image.new("RGB", im.size, "white")
    canvas.paste(im, mask=im.getchannel("A"))
    del im
    if detail or crop or small:
        lossless = canvas
        if max(canvas.size) > edge:
            lossless = canvas.copy()
            lossless.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        lossless.save(buf, "PNG", optimize=small)
        if buf.tell() <= maximum:
            return buf.getvalue(), "png", list(lossless.size)

    qualities = (95, 92, 90, 88) if detail or crop else (92, 90, 88, 85)
    if edge == TEXTURE_EDGE:
        qualities = (92,)
    payload = review_jpeg(canvas, maximum, qualities, edge)
    with Image.open(io.BytesIO(payload)) as result:
        return payload, "jpg", list(result.size)


def preview(
    root,
    keys,
    crop=None,
    repeat=False,
    detail=False,
    native=False,
    texture=False,
    *,
    external=None,
):
    from preview_budget import issue

    require(
        0 < len(keys) <= MAX_BATCH and (not (crop or native) or len(keys) == 1),
        "preview one crop/native image or up to two files",
    )
    require(not (texture and (native or detail)), "choose one review mode")
    folder = root / "reports/preview"
    folder.mkdir(parents=True, exist_ok=True)
    history = optional(root, "reports/preview/index.json")
    candidates = []
    for key in keys:
        if external is None:
            file, edge = image_source(root, key)
        else:
            file = external[key]
            edge = 1200 if key.startswith("competitor_refs/") else 1600
        maximum = 300_000 if edge == 1200 else 500_000
        if detail or crop:
            edge, maximum = 2000, 800_000
        if texture:
            edge, maximum = TEXTURE_EDGE, 1_500_000
        if native:
            edge, maximum = None, 3_000_000
        fingerprint = sha(file)
        if external is not None:
            require(key.split("/")[1] == fingerprint, "image changed during intake")
        stamp = digest(["review-v3", fingerprint, edge, crop, maximum, detail])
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
            dict(
                record,
                input=key,
                source=file.name
                if external is not None
                else file.relative_to(root).as_posix(),
            )
        )
    save(folder / "index.json", history)
    return issue(root, candidates, repeat)


def resume(root, *, checkpoint=False):
    # Only the automatic progress report can reuse a previous file check.
    # Explicit recovery, selection, production and packaging always verify bytes.
    previous = optional(root, "reports/verified_files.json") if checkpoint else {}
    verified = {}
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
            candidate(root, token, r, previous=previous.get(token), verified=verified)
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
                **{
                    k: r[k]
                    for k in (
                        "requested_size",
                        "native_size",
                        "native_file",
                        "upscaled",
                        "resolution_warning",
                        "mobile_target",
                    )
                    if k in r
                },
                "base": r.get("edit_source", {}).get("token"),
                "anchor": r.get("visual_anchor", {}).get("token"),
                "pilot_review": r.get("pilot_review", {}).get("token"),
                "changes": r.get("corrections", {}),
                "keep": r.get("preserve", []),
            }
        )
    pending = optional(root, "analysis/feature_review.json")
    from selection import pilot_facts, pilot_mismatches

    pilots = {}
    reconfirm = []
    for token, review in approvals.items():
        r = entries.get(token, {})
        if (
            review.get("approved") is True
            and r
            and r.get("sha256") == review.get("sha256")
            and review.get("approved_for", review.get("anchor_for"))
            in ("listing", "aplus")
            and token not in pending
            and token not in damaged
            and r.get("status") == "candidate"
            and checks.get(token, {}).get("verdict") in (None, "pass")
        ):
            slot = r["slot"].split("~")[0]
            if slot in plan.get("shots", {}) and review.get(
                "product_facts"
            ) != pilot_facts(root, plan["shots"][slot]):
                reconfirm.append(slot)
                continue
            pilots[slot] = {
                "token": token,
                "group": review.get("approved_for", review.get("anchor_for")),
                "upload_recorded": bool(review.get("upload_to")),
            }
    slots = {}
    working = optional(root, "analysis/working_versions.json")
    for key, row in plan.get("shots", {}).items():
        versions = history.get(key, [])
        latest = versions[-1] if versions else {}
        good = [
            v["token"]
            for v in versions
            if v["status"] == "pass" and v["token"] not in pending
        ]
        status = latest.get("status", "not_generated")
        if (
            key in pilots
            and pilots[key]["token"]
            == working.get(key, {}).get("token", latest.get("token"))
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
        if current in pending or (not current and latest.get("token") in pending):
            current = None
            status = "review"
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
        else "reconfirm pilot appearance"
        if reconfirm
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
    if next_action == "check approval before generation":
        if task["available"] == 0 and task["budget_mode"] != "unconfirmed":
            next_action = "stop paid requests and report remaining work"
        elif task["budget_mode"] == "on_demand":
            next_action = "check only the requested images and existing permissions"
    planned = sum(len(directions(row)) for row in plan.get("shots", {}).values())
    summary = {
        "preview_budget": preview_usage(root),
        "resolution_warnings": [
            {
                "slot": key,
                "token": v["token"],
                "requested": v.get("requested_size"),
                "native": v.get("native_size"),
                "upscaled": v.get("upscaled", False),
            }
            for key, versions in history.items()
            for v in versions
            if v.get("resolution_warning") or v.get("upscaled")
        ],
        "fact_reviews": len(pending),
        "pilot_mismatches": pilot_mismatches(entries, approvals),
        "reconfirm_pilots": reconfirm,
        "first_pass": {
            "planned": planned,
            "recommended": "on_demand",
            "fixed_options": [planned, planned + 2],
        }
        if not task["used"] and planned and task["budget_mode"] == "unconfirmed"
        else None,
        "task": task,
        "working": working,
        "unanchored": [
            key
            for key, versions in history.items()
            if key in slots
            and key != pilot_for(plan, key)
            and not plan["shots"][key].get("finished")
            and not versions[-1]["anchor"]
            and not versions[-1]["pilot_review"]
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
            "user_packages": [
                read(p) for p in (root / "reports").glob("selection-*.json")
            ],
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
    save(root / "reports/verified_files.json", verified)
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
    pending = optional(root, "analysis/feature_review.json")
    prior = [
        t
        for t, r in entries.items()
        if r["slot"] == record["slot"]
        and t != token
        and t not in pending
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
                and t not in pending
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
    if verdict == "pass":
        from features import relevant

        row = read(root / "analysis/image_plan.json")["shots"][
            record["slot"].split("~")[0]
        ]
        checks[token]["facts"] = digest(relevant(root, row))
    save(root / "analysis/decisions.json", checks)
    if token in pending:
        del pending[token]
        save(root / "analysis/feature_review.json", pending)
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
