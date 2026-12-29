"""Candidate review, targeted repair decisions, dry runs and accounting."""

import time
from decimal import Decimal

from PIL import Image
from project import (
    HOME,
    MIXED,
    config,
    digest,
    job,
    prompt,
    read,
    require,
    save,
    sha,
    snapshot,
    valid_slot,
)
from providers import Mock, Request, select
from studio import SRGB, verify

WEIGHTS = {
    "structure": 25,
    "material": 15,
    "details": 15,
    "physics": 15,
    "photography": 10,
    "composition": 10,
    "platform": 10,
}
FIX = {
    "structure": "restore subject from approved cutout",
    "quantity": "select a verified group photograph",
    "color": "reset exposure and color gains; check neutral reference",
    "material": "restore surface detail from original",
    "logo": "restore genuine label layer",
    "print": "restore non-mirrored print",
    "shadow": "rebuild only the contact shadow",
    "floating": "realign support plane and contact point",
    "background": "replace independent empty plate",
    "text": "re-typeset evidenced copy",
    "hands": "mask and correct hands only, restore protected pixels",
    "scale": "recompute placement from measured scale",
    "originality": "discard scene, re-brief independently",
    "missing_angle": "STOP: request missing photograph",
    "unrecoverable": "STOP: human review",
    "coverage": "fit full silhouette to 90 percent",
    "edges": "replace matte using reviewed grayscale mask",
    "rights": "STOP: resolve rights",
}


def evaluate(review, cfg):
    scores = review["scores"]
    require(
        scores.keys() == WEIGHTS.keys()
        and all(type(x) in (float, int) and 0 <= x <= 100 for x in scores.values()),
        "complete seven scores",
    )
    checks = review["checks"]
    require(
        checks.keys() == read(HOME / "templates/review.json")["checks"].keys()
        and all(type(v) == bool for v in checks.values()),
        "finish all checks",
    )
    require(
        review["reviewer"].strip() and review["evidence"].strip(),
        "record visual evidence",
    )
    total = round(sum(scores[k] * v for k, v in WEIGHTS.items()) / 100, 2)
    veto = [k for k, v in checks.items() if not v]
    if (
        review["risk_requires_human"] is not False
        and not review["human_clearance"].strip()
    ):
        veto.append("human")
    return {
        "score": total,
        "veto": veto,
        "passed": not veto
        and total >= cfg["quality_threshold"]
        and review["issues"] == [],
    }


def review_version(root, v):
    qc = verify(root, v)
    require(qc["profile"] == digest(snapshot(root)), "stale profile or rights")
    cfg = config(root)
    require(
        all(qc["recipe"][k] == cfg[k] for k in ("language", "market")),
        "market or language changed",
    )
    result = read(root / "reports" / (v + ".review.json"))
    pending = [
        key
        for section in ("scores", "checks")
        for key, value in result[section].items()
        if value is None
    ]
    if pending or not result.get("reviewer") or not result.get("evidence"):
        return {"status": "pending_review", "missing": pending, "passed": False}
    require(
        qc.get("identity"), "legacy candidate: render again for original comparison"
    )
    if qc["identity"]["flags"] and not result.get("identity_review", "").strip():
        return {
            "status": "pending_review",
            "missing": ["identity_review"],
            "passed": False,
            "flags": qc["identity"]["flags"],
        }
    outcome = evaluate(result, config(root))
    if (
        qc["recipe"]["kind"] in (*MIXED, "main_lifestyle")
        and cfg["market"].strip().lower().startswith("amazon")
    ):
        outcome.setdefault("marketplace_warnings", []).append(
            "Amazon main-image candidate uses a scene or mixed layout. Review current category rules before listing."
        )
    events = [read(f) for f in (root / "logs").glob("feedback-*.json")]
    decisions = [e for e in events if e["version"] == v and e["action"] != "suggest"]
    latest = max(decisions, key=lambda e: e["at"], default={})
    if latest.get("action") == "reject":
        outcome["veto"].append("user_rejected")
        outcome["passed"] = False
    record = {"version": v, "review": result, "outcome": outcome}
    save(
        root
        / ("reports" if outcome["passed"] else "rejected")
        / (v + "-" + digest(record)[:12] + ".decision.json"),
        record,
    )
    return outcome


def best(root, slot):
    valid_slot(slot)
    choices = []
    for file in (root / "reports").glob(slot + "-*.review.json"):
        v = file.name.split(".")[0]
        if v.rsplit("-", 1)[0] != slot:
            continue
        try:
            dec = review_version(root, v)
        except (ValueError, KeyError, OSError):
            continue
        if dec["passed"]:
            choices.append((dec["score"], v))
    return max(choices, default=None)


def export(root, v, fmt):
    outcome = review_version(root, v)
    require(outcome["passed"], "review blocked")
    slot = v.rsplit("-", 1)[0]
    out = root / "output" / slot
    out.mkdir(exist_ok=True)
    target = out / (v + "." + fmt)
    source = root / "candidates" / (v + ".png")
    if fmt == "png":
        data = source.read_bytes()
    else:
        import io

        buf = io.BytesIO()
        with Image.open(source) as im:
            im.save(
                buf,
                format="JPEG",
                quality=97,
                subsampling=0,
                icc_profile=im.info.get("icc_profile", SRGB),
            )
        data = buf.getvalue()
    if target.exists():
        require(target.read_bytes() == data, "output exists with different content")
    else:
        with target.open("xb") as f:
            f.write(data)
    from studio import check

    report = check(target)
    report.update(review=outcome, lossy=fmt != "png", master_sha=sha(source))
    save(root / "reports" / (target.name + ".export.json"), report)
    return target.relative_to(root).as_posix()


def repair(root, v, issue, apply=False):
    import re

    require(
        re.fullmatch(r"(MAIN|PT\d\d|A-PLUS(-\d\d)?)-[0-9a-f]{16}", v), "invalid version"
    )
    slot = v.rsplit("-", 1)[0]
    qc = read(root / "reports" / (v + ".json"))
    s, row = job(root, slot)
    require(qc["profile"] == digest(s), "stale review")
    require(issue in FIX, "choose a documented defect")
    count = qc["recipe"].get("round", 0) + 1
    if count > config(root)["max_rework"] or FIX[issue].startswith("STOP"):
        return {
            "stop": FIX[issue] if FIX[issue].startswith("STOP") else "rework limit",
            "best": best(root, slot),
        }
    require(
        all(qc["recipe"].get(k) == value for k, value in row.items()),
        "plan no longer matches failed version",
    )
    proposal = dict(
        row, round=count, previous=v, repair=FIX[issue], ready=False, change=""
    )
    if issue == "coverage":
        proposal.pop("product_box", None)
        proposal.update(fill=0.90, change="fit")
    if issue == "color":
        proposal.update(gains=[1, 1, 1], ev=0, change="remove corrections")
    if issue == "shadow":
        proposal.update(shadow=None, change="remove synthetic shadow")
    file = root / "rejected" / (v + "-" + issue + ".proposal.json")
    save(file, proposal)
    if apply:
        from studio import render

        require(
            issue == "coverage"
            and "coverage" in qc["errors"]
            and (row.get("fill") != 0.90 or "product_box" in row),
            "only verified low coverage can be auto-corrected",
        )
        path = root / "analysis/image_plan.json"
        original = read(path)
        new = read(path)
        new["shots"][slot] = dict(proposal, ready=True)
        save(path, new)
        try:
            return render(root, slot)
        except Exception:
            save(path, original)
            raise
    return file.name


def simulate(root, slot, op, strategy=None, count=1, fault=None):
    s, row = job(root, slot)
    cfg = config(root)
    budget = cfg["budget"]
    require(budget["max_parallel_requests"] >= 1, "parallel limit")
    text = prompt(root, slot, s, row)
    roles = {row["source"]: "primary", **row["roles"]}
    if row.get("panel_source"):
        roles[row["panel_source"]] = "verified scene or effect"
    refs = (
        tuple((s["hashes"][k], role) for k, role in roles.items())
        if op != "text_to_image"
        else ()
    )
    if row["route"] == "B":
        require(not refs, "background route sends no product")
    req = Request(
        op, text, tuple(row["size"]), refs, s["hashes"].get(row.get("mask")), count
    )
    providers = select(req, strategy or cfg["strategy"])
    ledger = root / "logs/mock.json"
    entries = read(ledger) if ledger.exists() else {}
    results = []

    # Reserve the entire requested comparison before starting either side.
    def identifier(m):
        return digest([s, row, vars(req), m.name, "mock-v1"])

    active = [e for e in entries.values() if e["status"] != "offline"]
    missing = [
        m for m in providers if entries.get(identifier(m), {}).get("status") != "done"
    ]
    require(
        not missing
        or not any(
            e["status"] in ("pending", "unknown") and e["slot"] == slot for e in active
        ),
        "reconcile before retry",
    )
    cost = sum(m.estimate_cost(req) for m in missing)
    if missing:
        for field, value in (
            (
                "max_images_per_task",
                sum(e["count"] for e in active) + len(missing) * count,
            ),
            ("max_cost_per_task", sum(Decimal(e["quote"]) for e in active) + cost),
            (
                "max_cost_per_image",
                sum(Decimal(e["quote"]) for e in active if e["slot"] == slot) + cost,
            ),
        ):
            limit = budget[field]
            require(
                limit is None or value <= Decimal(str(limit)),
                "budget reached: " + field,
            )
    for m in providers:
        require(isinstance(m, Mock), "offline only")
        m.fault = fault
        key = identifier(m)
        path = root / "candidates/mock" / key
        prior = entries.get(key, {})
        if prior.get("status") == "done":
            require(
                len(prior["images"]) == count
                and all(
                    name == f"{i}.png" and sha(path / name) == h
                    for i, (name, h) in enumerate(prior["images"].items())
                ),
                "mock cache invalid",
            )
            results.append(prior)
            continue
        require(
            prior.get("status") not in ("pending", "unknown"), "reconcile before retry"
        )
        quote = m.estimate_cost(req)
        path.mkdir(parents=True, exist_ok=True)
        record = {
            "slot": slot,
            "key": key,
            "provider": m.name,
            "version": "mock-v1",
            "op": op,
            "category": row["kind"],
            "count": count,
            "quote": str(quote),
            "actual": 0,
            "attempts": prior.get("attempts", []),
        }
        entries[key] = record
        for attempt in range(budget["max_retries_per_image"] + 1):
            record.update(status="pending")
            record["attempts"].append({"at": time.time(), "status": "pending"})
            save(ledger, entries)
            try:
                fn = m.edit_image if refs else m.generate_image
                images = fn(req, key=key, timeout=90)
            except ConnectionRefusedError:
                record["status"] = "offline"
            except TimeoutError:
                record["status"] = "unknown"
            else:
                record["images"] = {}
                for i, image in enumerate(images):
                    target = path / f"{i}.png"
                    image.save(target)
                    record["images"][target.name] = sha(target)
                record["status"] = "done"
            record["attempts"][-1]["status"] = record["status"]
            save(ledger, entries)
            if record["status"] != "offline":
                break
        require(record.get("status") == "done", "mock interrupted; inspect ledger")
        results.append(record)
    return results
