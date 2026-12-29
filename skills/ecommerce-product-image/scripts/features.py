"""SKU-wide corrections, tracked separately from shot-specific editing instructions."""

from project import digest, read, require, save, sha
from revisions import FIELD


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
    plan = read(a / "image_plan.json")
    save(a / ("features-" + digest(data)[:16] + ".json"), data)
    data[key] = row
    save(f, data)
    return {
        "changed": True,
        "check_shots": list(plan["shots"]),
        "recheck_prompts_and_approval": True,
    }


def apply(root, state):
    path = root / "analysis/feature_updates.json"
    if not path.exists():
        return state
    updates = read(path)
    facts = state["facts"].copy()
    for key, row in updates.items():
        if row["source"] == "photo":
            require(
                row["sha256"]
                == state["hashes"].get(row["evidence"])
                == sha(root / "input" / row["evidence"]),
                "stale photo correction",
            )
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
