"""Task-wide accounting. The live ledgers remain the source of per-request evidence."""

import os
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from project import config, read, require, save


def task_root(root):
    # Versions belong under TASK/versions/VERSION/SKU.
    if (
        root.parent.parent.name == "versions"
        and (root.parent.parent.parent / "settings.json").is_file()
    ):
        parent = root.parent.parent.parent
        require(parent.name == root.name, "version must keep the original SKU")
        return parent
    return root


@contextmanager
def task_lock(root):
    path = task_root(root) / ".image-task.lock"
    try:
        with path.open("x") as stream:
            stream.write(str(os.getpid()))
    except FileExistsError:
        raise ValueError("another task version is busy; verify owner before recovery")
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def demand_grant(root):
    """Only the original project owns the grant. Versions never copy it."""
    parent = task_root(root)
    path = parent / "analysis/on_demand.json"
    if not path.exists():
        return None
    grant = read(path)
    require(
        isinstance(grant, dict)
        and grant.get("sku") == parent.name
        and isinstance(grant.get("id"), str)
        and grant["id"].strip()
        and type(grant.get("active")) is bool
        and isinstance(grant.get("evidence"), str)
        and grant["evidence"].strip(),
        "invalid project budget authorization",
    )
    return grant


def set_on_demand(root, evidence=None):
    """Record explicit consent or stop, without changing existing limits or rights."""
    require(root == task_root(root), "manage budget in the original project")
    with task_lock(root):
        previous = demand_grant(root)
        if evidence is None:
            require(previous and previous["active"], "no active on-demand grant")
            grant = dict(previous, active=False)
        else:
            require(evidence.strip(), "record explicit project consent")
            require(not previous or not previous["active"], "already on demand")
            _, limit = account(root)
            require(limit is None, "keep existing fixed request limit")
            check_cost_limits(config(root)["budget"])
            grant = {
                "sku": root.name,
                "id": uuid4().hex,
                "active": True,
                "evidence": evidence.strip(),
            }
        save(root / "analysis/on_demand.json", grant)
    return usage(root)


def check_cost_limits(*budgets):
    require(
        all(
            b.get(k) is None
            for b in budgets
            for k in ("max_cost_per_image", "max_cost_per_task")
        ),
        "cannot guarantee monetary limits",
    )


def unlimited_allowed(root):
    grant = demand_grant(root)
    if grant is not None:
        return grant["active"]
    # Legacy permission is local to the version in which it was granted.
    path = root / "analysis/approval.json"
    reason = read(path).get("unlimited_requests") if path.is_file() else None
    return isinstance(reason, str) and bool(reason.strip())


def position(root, slot):
    key = slot.split("~")[0]
    provenance = root / "reports/provenance.json"
    if provenance.is_file():
        label = read(provenance).get("mapping", {}).get(key)
        if label:
            return str(label).split()[0]
    return key


def account(root, persist=False):
    root = root.resolve()
    parent = task_root(root)
    path = parent / "request-ledger.json"
    require(not path.is_symlink(), "invalid task ledger")
    data = read(path) if path.is_file() else {}
    folders = set(data.get("versions", [])) | {".", root.relative_to(parent).as_posix()}
    folders.update(
        p.parent.parent.relative_to(parent).as_posix()
        for p in parent.glob("versions/*/*/logs/live.json")
        if p.parent.parent.name == parent.name
    )
    existing = {r["token"]: r for r in data.get("requests", [])}
    require(
        len(existing) == len(data.get("requests", [])),
        "duplicate ledger tokens need reconciliation",
    )
    for folder in sorted(folders):
        base = parent / folder
        require(
            base.resolve() == base
            and base.is_relative_to(parent)
            and ".." not in Path(folder).parts,
            "invalid version directory",
        )
        local = base / "logs/live.json"
        if not local.exists():
            continue
        require(local.resolve() == local, "invalid version ledger")
        for key, row in read(local).items():
            prior = existing.get(key)
            if prior and prior["project"] != folder:
                # A copied pilot is still one physical POST.
                require(
                    prior.get("started") == row.get("started"),
                    "ambiguous duplicate request",
                )
                continue
            record = dict(prior or {}, project=folder, token=key)
            record.update(
                {
                    k: row[k]
                    for k in (
                        "slot",
                        "provider",
                        "status",
                        "started",
                        "elapsed",
                        "body_bytes",
                    )
                    if k in row
                }
            )
            grant = row.get("edit_source", {}).get("grant_hash")
            if grant:
                record["edit_grant"] = grant
            record.setdefault("position", position(base, row.get("slot", "unknown")))
            if row.get("status") == "unknown":
                record["accepted_unknown"] = bool(
                    row.get("acknowledged_charge") or row.get("reserved_for_switch")
                )
                record["gpt_only"] = bool(
                    row.get("reserved_for_switch")
                    and not row.get("acknowledged_charge")
                )
            existing[key] = record
    configured = config(parent)["budget"]["max_images_per_task"]
    recorded = data["max_images_per_task"] if data else configured
    limits = [n for n in (configured, recorded) if n is not None]
    require(all(type(n) is int and n >= 0 for n in limits), "invalid shared limit")
    limit = min(limits, default=None)
    if persist and (data or len(folders) > 1):
        data.update(
            task_id=parent.name,
            versions=sorted(folders),
            requests=list(existing.values()),
            max_images_per_task=recorded,
        )
        save(path, data)
    return existing, limit


def usage(root):
    entries, limit = account(root)
    unknown = sum(r.get("status") == "unknown" for r in entries.values())
    times = sorted(
        (r["started"], r["started"] + r["elapsed"])
        for r in entries.values()
        if all(isinstance(r.get(k), (int, float)) for k in ("started", "elapsed"))
    )
    end = busy = 0
    for start, stop in times:
        busy += max(0, stop - max(end, start))
        end = max(end, stop)
    timing = {
        "timed": len(times),
        "active_seconds": round(busy, 3) if times else None,
        "span_seconds": round(end - times[0][0], 3) if times else None,
    }
    local = config(root)["budget"]["max_images_per_task"]
    local_used = (
        len(read(root / "logs/live.json")) if (root / "logs/live.json").exists() else 0
    )
    remaining = [
        n - used
        for n, used in ((limit, len(entries)), (local, local_used))
        if n is not None
    ]
    grant = demand_grant(root)
    if grant and not grant["active"]:
        mode = "stopped"
    elif remaining:
        mode = "fixed"
    elif grant:
        mode = "on_demand"
    else:
        mode = "legacy_unlimited" if unlimited_allowed(root) else "unconfirmed"
    return {
        "budget_mode": mode,
        "version_limit": local,
        "version_used": local_used,
        "request_timing": timing,
        "used": len(entries),
        "limit": limit,
        "remaining": max(0, min(remaining)) if remaining else None,
        "available": max(0, min(remaining)) if remaining else (None if mode in ("on_demand", "legacy_unlimited") else 0),
        "unknown": unknown,
    }


def check_batch(root, requests):
    entries, limit = account(root)
    cfg = config(root)
    parent_cfg = config(task_root(root))
    budgets = (cfg["budget"], parent_cfg["budget"])
    check_cost_limits(*budgets)
    grant = demand_grant(root)
    require(not grant or grant["active"], "on-demand generation stopped")
    reserves = [b.get("reserve_images", 0) for b in budgets]
    require(all(type(n) is int and n >= 0 for n in reserves), "invalid reserve")
    reserve = max(reserves)
    local = cfg["budget"]["max_images_per_task"]
    if local is not None and task_root(root) != root:
        ledger = root / "logs/live.json"
        used = len(read(ledger)) if ledger.exists() else 0
        require(
            type(local) is int and used + len(requests) + reserves[0] <= local,
            "version request budget exhausted",
        )
    if limit is None and task_root(root) != root:
        require(
            unlimited_allowed(task_root(root)),
            "set an explicit shared task limit before creating a new version",
        )
    require(
        limit is None
        or (type(limit) is int and len(entries) + len(requests) + reserve <= limit),
        f"shared request budget {len(entries)}/{limit}. Stop and report the gap",
    )
    require(
        not any(
            r.get("status") == "unknown" and not r.get("accepted_unknown")
            for r in entries.values()
        ),
        "unresolved request: confirm billing or explicitly acknowledge the occupied request in its original version",
    )
    if any(r.get("gpt_only") for r in entries.values()):
        require(
            all(req[1].get("provider") == "gpt_image" for req in requests),
            "reserved switch is GPT only",
        )
    counts = Counter(
        r.get("position", r.get("slot"))
        for r in entries.values()
        if r.get("status") == "candidate"
    )
    cap = 1 + min(
        2,
        cfg.get("max_rework", 2),
        parent_cfg.get("max_rework", 2),
        *(b.get("max_retries_per_image", 2) for b in budgets),
    )
    grants = {r.get("edit_grant") for r in entries.values()}
    for token, info, *_ in requests:
        grant = info.get("edit_source", {}).get("grant_hash")
        if grant:
            require(
                grant not in grants, "single-use edit authorization already submitted"
            )
            grants.add(grant)
        require(
            token not in entries,
            "existing task request: inspect original version, do not replay",
        )
        key = position(root, info["slot"])
        counts[key] += 1
        require(
            counts[key] <= cap,
            f"{key}: reached {cap} image attempts; stop and reassess source, layout or provider",
        )
