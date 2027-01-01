"""Task-wide accounting. The live ledgers remain the source of per-request evidence."""

import os
import re
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from project import config, digest, read, require, save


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


def _migrate(root, expected, versions, grant):
    """Only clear explicitly named, matching counters. Never touch request records."""
    require(
        type(expected) is int and expected >= 0, "confirm the old fixed request limit"
    )
    paths = [root / "settings.json"]
    for name in versions:
        require(
            name
            and name not in (".", "..")
            and Path(name).name == name
            and not any(c in name for c in "/\\:"),
            "invalid version name",
        )
        child = root / "versions" / name / root.name
        require(
            child.resolve() == child and not (child / ".studio.lock").exists(),
            "invalid or busy version",
        )
        paths.append(child / "settings.json")
    ledger = root / "request-ledger.json"
    if ledger.exists():
        paths.append(ledger)
    updates = {}
    for path in paths:
        require(
            path.resolve() == path and path.stat().st_nlink == 1, "invalid budget file"
        )
        data = read(path)
        budget = data if path == ledger else data["budget"]
        check_cost_limits(budget)
        limit = budget["max_images_per_task"]
        if limit is None:
            continue
        require(
            type(limit) is int and limit == expected,
            "fixed request limit changed or conflicts",
        )
        budget["max_images_per_task"] = None
        updates[path] = data
    require(updates, "no matching fixed request limit")
    grant["migration"] = {
        "previous_limit": expected,
        "files": [p.relative_to(root).as_posix() for p in updates],
    }
    # The task lock excludes dispatch. A crash between atomic writes leaves
    # a stopped grant, even if a legacy approval once allowed unlimited use.
    save(root / "analysis/on_demand.json", dict(grant, active=False))
    for path, data in updates.items():
        save(path, data)


def set_on_demand(root, evidence=None, *, replace_fixed=None, versions=()):
    """Only explicit project consent may replace a confirmed request count."""
    root = root.resolve()
    require(root == task_root(root), "manage budget in the original project")
    require(
        not versions or replace_fixed is not None, "specify the old fixed request limit"
    )
    with task_lock(root):
        previous = demand_grant(root)
        if evidence is None:
            require(replace_fixed is None, "stop cannot replace a fixed request limit")
            require(previous and previous["active"], "no active on-demand grant")
            grant = dict(previous, active=False)
        else:
            require(evidence.strip(), "record explicit project consent")
            require(
                not previous or not previous["active"] or replace_fixed is not None,
                "already on demand",
            )
            _, limit = account(root)
            require(
                limit is None or replace_fixed == limit,
                "keep existing fixed request limit",
            )
            check_cost_limits(config(root)["budget"])
            grant = {
                "sku": root.name,
                "id": uuid4().hex,
                "active": True,
                "evidence": evidence.strip(),
            }
            if replace_fixed is not None:
                _migrate(root, replace_fixed, versions, grant)
        if previous:
            save(
                root / "analysis/budget_history" / (digest(previous) + ".json"),
                previous,
            )
        save(root / "analysis/on_demand.json", grant)
    return usage(root)


COST_BLOCK = "cannot guarantee monetary limits"


def has_cost_limit(*budgets):
    return any(
        b.get(k) is not None
        for b in budgets
        for k in ("max_cost_per_image", "max_cost_per_task")
    )


def check_cost_limits(*budgets):
    require(not has_cost_limit(*budgets), COST_BLOCK)


def unlimited_allowed(root):
    grant = demand_grant(root)
    if grant is not None:
        return grant["active"]
    # Legacy permission is local to the version in which it was granted.
    path = root / "analysis/approval.json"
    reason = read(path).get("unlimited_requests") if path.is_file() else None
    return isinstance(reason, str) and bool(reason.strip())


def _mapping(root):
    provenance = root / "reports/provenance.json"
    return read(provenance).get("mapping", {}) if provenance.is_file() else {}


def _legacy_key(mapping, slot):
    key = slot.split("~")[0]
    return str(mapping.get(key) or key).split()[0]


def _purpose(slot, row):
    """Use a documented, stable buying purpose, never editable copy or version names."""
    if "purpose_id" not in row:
        return None
    key = row["purpose_id"]
    evidence = row.get("evidence")
    require(
        isinstance(key, str)
        and re.fullmatch("[a-z]+(?:-[a-z]+)*", key)
        and isinstance(evidence, str)
        and evidence.strip(),
        "document a stable purpose_id and evidence",
    )
    channel = "aplus" if slot.startswith("A-PLUS") else "listing"
    device = row.get("device", "desktop") if channel == "aplus" else "desktop"
    require(device in ("desktop", "mobile"), "invalid purpose device")
    return f"purpose:{channel}:{device}:{key}"


def _positions(root, entries, requests, shots):
    if shots is None:
        path = root / "analysis/image_plan.json"
        shots = read(path)["shots"] if path.is_file() else {}
    mapping = _mapping(root)
    folder = root.relative_to(task_root(root)).as_posix()
    # An existing local slot cannot be re-labelled to gain attempts.
    prior = {
        r["slot"].split("~")[0]: r["position"]
        for r in entries.values()
        if r["project"] == folder and "slot" in r
    }
    for token, info, *_ in requests:
        slot = info["slot"].split("~")[0]
        legacy = _legacy_key(mapping, slot)
        source = info.get("edit_source", {}).get("token")
        if source:
            require(source in entries, "missing original edit request")
            key = entries[source]["position"]
        elif slot in prior:
            key = prior[slot]
        elif slot in mapping:
            key = legacy
        else:
            key = _purpose(slot, shots.get(slot, {})) or legacy
        yield token, key, legacy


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
        mapping = _mapping(base)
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
            legacy = _legacy_key(mapping, row.get("slot", "unknown"))
            record.setdefault("position", row.get("position", legacy))
            record.setdefault("legacy_slot", row.get("legacy_slot", legacy))
            if row.get("status") == "unknown":
                record["accepted_unknown"] = bool(
                    row.get("acknowledged_charge") or row.get("reserved_for_switch")
                )
                record["gpt_only"] = bool(
                    row.get("reserved_for_switch")
                    and not row.get("acknowledged_charge")
                )
            existing[key] = record
    for record in existing.values():
        if "position" not in record:
            record["position"] = record.get("slot", "unknown").split("~")[0]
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


def local_authorized(root, budget):
    # A fixed parent cap alone never authorizes an unconfigured child.
    return budget["max_images_per_task"] is not None or unlimited_allowed(root)


def _capacity(root, entries, limit, budgets):
    """One count calculation for estimates, resume and dispatch under the task lock."""
    parent = task_root(root)
    local = budgets[0]["max_images_per_task"]
    require(
        local is None or (type(local) is int and local >= 0), "invalid version limit"
    )
    ledger = root / "logs/live.json"
    used = len(read(ledger)) if ledger.exists() else 0
    reserves = [b.get("reserve_images", 0) for b in budgets]
    require(all(type(n) is int and n >= 0 for n in reserves), "invalid reserve")
    balances = {}
    if local is not None and parent != root:
        balances["version"] = (local - used, reserves[0])
    if limit is not None:
        balances["shared"] = (limit - len(entries), max(reserves))
    grant = demand_grant(root)
    reason = None
    if grant and not grant["active"]:
        mode = "stopped"
        reason = "on-demand budget stopped"
    elif balances:
        mode = "fixed"
    elif grant:
        mode = "on_demand"
    else:
        mode = "legacy_unlimited" if unlimited_allowed(root) else "unconfirmed"
    if not reason:
        if has_cost_limit(*budgets):
            reason = COST_BLOCK
        elif any(
            r.get("status") == "unknown" and not r.get("accepted_unknown")
            for r in entries.values()
        ):
            reason = "unresolved request: reconcile billing in its original version"
        elif mode == "unconfirmed":
            reason = "image budget not authorized"
        elif (
            limit is None
            and parent != root
            and not grant
            and not unlimited_allowed(parent)
        ):
            reason = "set an explicit shared task limit before creating a new version"
    net = {key: max(0, n - reserve) for key, (n, reserve) in balances.items()}
    return {
        "budget_mode": mode,
        "version_limit": local,
        "version_used": used,
        "used": len(entries),
        "limit": limit,
        "remaining": min((max(0, n) for n, _ in balances.values()), default=None),
        "available": 0 if reason else min(net.values(), default=None),
        "binding_limit": min(net, key=net.get) if net else None,
        "blocked": reason,
    }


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
    current = config(root)["budget"]
    parent = task_root(root)
    shared = current if parent == root else config(parent)["budget"]
    state = _capacity(root, entries, limit, (current, shared))
    if (
        not state["blocked"]
        and state["budget_mode"] == "fixed"
        and not local_authorized(root, current)
    ):
        state.update(blocked="version budget not authorized", available=0)
    return dict(state, request_timing=timing, unknown=unknown)


def check_batch(root, requests, *, shots=None):
    entries, limit = account(root)
    cfg = config(root)
    parent = task_root(root)
    parent_cfg = cfg if parent == root else config(parent)
    budgets = (cfg["budget"], parent_cfg["budget"])
    state = _capacity(root, entries, limit, budgets)
    require(not state["blocked"], state["blocked"])
    available = state["available"]
    if available is not None and len(requests) > available:
        raise ValueError(
            f"{state['binding_limit']} request budget exhausted: "
            f"available {available}, requested {len(requests)}, gap {len(requests) - available}"
        )
    if any(r.get("gpt_only") for r in entries.values()):
        require(
            all(req[1].get("provider") == "gpt_image" for req in requests),
            "reserved switch is GPT only",
        )
    counts = Counter()
    named_by_number = Counter()

    def count_attempt(key, number):
        # Unclassified work still counts against its original number. Only
        # documented purposes may distinguish unrelated work at that number.
        counts[key] += 1
        if key.startswith("purpose:"):
            named_by_number[number] += 1
            return counts[key] + counts[number]
        return counts[key] + named_by_number[key]

    for record in entries.values():
        if record.get("status") == "candidate":
            key = record["position"]
            count_attempt(key, record.get("legacy_slot", key))
    positions = {}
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
    for token, key, legacy in _positions(root, entries, requests, shots):
        count = count_attempt(key, legacy)
        positions[token] = {"position": key, "legacy_slot": legacy}
        require(
            count <= cap,
            f"{key}: reached {cap} image attempts; stop and reassess source, layout or provider",
        )
    if state["budget_mode"] == "fixed":
        require(local_authorized(root, budgets[0]), "version budget not authorized")
    return positions
