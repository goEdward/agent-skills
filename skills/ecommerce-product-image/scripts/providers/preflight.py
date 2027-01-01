"""Validate the final, ordered image payload against a freshly prepared request."""

import re

from project import config, digest, read, require

from providers.task import demand_grant, unlimited_allowed


def scope(root, name, spec, slot=None, *, plan=None):
    """Keep the full-plan digest compatible with existing approvals."""
    if plan is None:
        plan = read(root / "analysis/image_plan.json")
    if slot is not None:
        row = plan["shots"][slot]
        pilot = None if "finished" in row else pilot_for(plan, slot)
        shots = {slot: row}
        if pilot:
            shots[pilot] = plan["shots"][pilot]
        plan = {k: v for k, v in plan.items() if k not in ("shots", "pilots")}
        plan.update(shots=shots, target=slot, pilot=pilot)
    cfg = config(root)
    data = [
        plan,
        list(plan["shots"]),
        name,
        spec["model"],
        spec["base_url"],
        cfg["budget"],
    ]
    grant = demand_grant(root)
    if grant:
        data.append(["on_demand", grant["id"], grant["active"]])
    if "max_request_bytes" in cfg:
        data.append(
            [
                cfg["max_request_bytes"],
                cfg.get("max_rework"),
                spec.get("timeout_seconds"),
            ]
        )
    from market_units import labels_for

    localized = {
        k: labels_for(v, cfg)
        for k, v in plan["shots"].items()
        if v.get("approved_labels")
    }
    if (
        cfg.get("market") != "Amazon US"
        or cfg.get("display_units", "auto") != "auto"
        or any(
            labels != plan["shots"][k]["approved_labels"]
            for k, labels in localized.items()
        )
    ):
        data.append([cfg.get("market"), cfg.get("display_units", "auto"), localized])
    updates = root / "analysis/feature_updates.json"
    if updates.exists():
        facts = read(updates)
        if slot is not None:
            from features import affects

            facts = {
                k: v
                for k, v in facts.items()
                if any(affects(r, k) for r in shots.values())
            }
        if facts or slot is None:
            data.append(facts)
    return digest(data)


def approved_scope(root, name, spec, plan, slots, previous=()):
    # Full approvals always require an exact full match, even for a pilot alone.
    targets = {s.split("~")[0] for s in slots}
    if len(targets) == 1:
        value = scope(root, name, spec, next(iter(targets)), plan=plan)
        if not previous or value in previous:
            return value
    return scope(root, name, spec, plan=plan)


def pilot_for(plan, slot):
    group = "aplus" if slot.startswith("A-PLUS") else "listing"
    shots = {
        k: v
        for k, v in plan["shots"].items()
        if k.startswith("A-PLUS") == (group == "aplus")
    }
    choice = plan.get("pilots", {}).get(group) or (
        "MAIN"
        if group == "listing" and "MAIN" in shots
        else next(
            (k for k, v in shots.items() if v["kind"] == "lifestyle"), next(iter(shots))
        )
    )
    require(choice in shots, "invalid pilot selection")
    return choice


def normalized_body(req):
    _, info, _, endpoint, body, _, _, content_type = req
    if info["provider"] == "gemini":
        require(content_type == "application/json", "unexpected provider content type")
        return body
    m = re.fullmatch(
        r"multipart/form-data; boundary=([A-Za-z0-9_-]{12,80})", content_type
    )
    require(endpoint == "/v1/images/edits" and m, "expected GPT image edit")
    boundary = b"--" + m[1].encode()
    require(
        body.startswith(boundary + b"\r\n") and body.endswith(boundary + b"--\r\n"),
        "invalid multipart body",
    )
    return body.replace(boundary, b"--BOUNDARY")


def within_budget(root, total):
    cfg = config(root)["budget"]
    limit = cfg["max_images_per_task"]
    reserve = cfg.get("reserve_images", 0)
    if type(reserve) is not int or reserve < 0:
        return False
    if type(limit) is int:
        return total + reserve <= limit
    if limit is not None:
        return False
    return unlimited_allowed(root)


def validate_batch(root, requests, entries, parallel):
    from providers.live import prepare, profile, selector

    path = root / "logs/live.json"
    require(entries == (read(path) if path.exists() else {}), "stale request ledger")
    cfg = config(root)["budget"]
    require(
        0 < parallel <= cfg["max_parallel_requests"]
        and within_budget(root, len(entries) + len(requests)),
        "unapproved budget",
    )
    require(
        requests and len({r[0] for r in requests}) == len(requests),
        "duplicate or empty batch",
    )
    require(len({r[1]["slot"] for r in requests}) == len(requests), "duplicate shot")
    plan = read(root / "analysis/image_plan.json")
    reviews = root / "analysis/series_reviews.json"
    reviews = read(reviews) if reviews.exists() else {}
    approval_file = root / "analysis/approval.json"
    require(approval_file.exists(), "missing approval")
    approval = read(approval_file)
    grant = demand_grant(root)
    if grant:
        basis = approval.get("user_request")
        require(
            grant["active"] and isinstance(basis, str) and basis.strip(),
            "record the explicit user request for this batch",
        )
        tokens = [r[0] for r in requests]
    cache = {}
    scopes = {}
    slots = [r[1]["slot"] for r in requests]
    for req in requests:
        token, info, spec, endpoint, _, size, text, _ = req
        name, current = profile(selector(info))
        provider = (
            name,
            current["model"],
            current["base_url"],
            current.get("timeout_seconds"),
        )
        if provider not in scopes:
            scopes[provider] = approved_scope(
                root,
                name,
                current,
                plan,
                slots,
                (approval.get("scope"), approval.get("fallback_scope")),
            )
        current_scope = scopes[provider]
        require(
            (
                approval.get("scope") == current_scope
                or (
                    approval.get("fallback_scope") == current_scope
                    and approval.get("fallback_consent")
                    and len(requests) == 1
                    and approval.get("fallback_preview")
                    == digest(
                        [
                            [info["slot"]],
                            [token],
                            [token],
                            "smart",
                            cfg["max_parallel_requests"],
                            cfg["max_images_per_task"],
                            cfg.get("reserve_images", 0),
                        ]
                    )
                )
            )
            and all(
                isinstance(approval.get(k), str) and approval[k].strip()
                for k in ("identity", "storyboard", "consent")
            ),
            "approval changed",
        )
        if grant:
            key = (
                "requested_tokens"
                if approval.get("scope") == current_scope
                else "fallback_requested_tokens"
            )
            require(
                approval.get(key) == tokens,
                "submit only the explicitly requested images",
            )
        slot = info["slot"]
        base = slot.split("~")[0]
        row = plan["shots"][base]
        pilot = pilot_for(plan, base)
        require(
            row["route"] in ("C", "D")
            and info["references"]
            and all(
                k.startswith(("self_photos/", "supplier_photos/"))
                or (info.get("finished") and k.startswith("finished/"))
                for k in info["references"]
            ),
            "original product photos required"
            if "finished" not in row
            else "verified finished references required",
        )
        if "finished" in row:
            require(
                info.get("finished", {}).get("binding") == digest(row["finished"])
                and all(k.startswith("finished/") for k in info["references"])
                and not info.get("visual_anchor")
                and not info.get("pilot_review"),
                "missing confirmed finished images",
            )
        elif slot == pilot or (base == pilot and "use_style" in row):
            declared = [
                pilot,
                *[f"{pilot}~{i}" for i in range(2, len(row.get("variants") or []) + 1)],
            ]
            require(
                (
                    len(requests) == 1
                    or (
                        "use_style" in row
                        and all(r[1]["slot"] in declared for r in requests)
                    )
                )
                and not info.get("visual_anchor")
                and not info.get("pilot_review"),
                "submit one pilot first",
            )
        else:
            key = (info.get("visual_anchor") or info.get("pilot_review", {})).get(
                "token"
            )
            require(
                key
                and entries.get(key, {}).get("slot", "").split("~")[0] == pilot
                and reviews.get(key, {}).get("approved") is True,
                "missing approved pilot for this group",
            )
        require(
            bool(row.get("revision")) == bool(info.get("edit_source")),
            "missing edit source",
        )
        if not row.get("revision") and any(
            v.get("slot") == slot and v.get("status") == "candidate"
            for v in entries.values()
        ):
            require(
                str(row.get("redesign_reason") or "").strip(),
                "existing candidate: resume, revise, or document redesign",
            )
        fresh = prepare(root, slot, selector(info), anchor_cache=cache)
        require(
            (token, info, endpoint, size, text)
            == (fresh[0], fresh[1], fresh[3], fresh[5], fresh[6])
            and spec == current
            and normalized_body(req) == normalized_body(fresh),
            "payload changed: preview again",
        )
    from providers.image_budget import batch_width

    safe, _ = batch_width(requests, entries, parallel)
    require(safe == parallel, "reduce batch concurrency and preview again")
