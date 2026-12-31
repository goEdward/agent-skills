"""Persistent, content-bound visual observations for private image projects."""

import re

from product_facts import canonical
from project import read, require, save, sha
from recovery import candidate, optional
from source_review import NOTES as PATH
from source_review import classification

FIELD = re.compile(r"[a-z][a-z0-9_.-]{0,63}")


def target(root, source):
    if re.fullmatch("[a-f0-9]{64}", source):
        record = optional(root, "logs/live.json").get(source)
        require(record is not None, "unknown candidate token")
        path = candidate(root, source, record)
        return path, {"type": "candidate", "token": source, "slot": record["slot"]}
    from recovery import image_source

    path, _ = image_source(root, source, assets_only=True)
    return path, {"type": "asset", "key": source}


def list_notes(root, source=None):
    data = optional(root, PATH)
    result = []
    for row in data.get("images", []):
        if source and source != row["source"].get("key", row["source"].get("token")):
            continue
        if row["source"]["type"] == "intake":
            result.append({**row, "status": "pending_import"})
            continue
        try:
            path, current = target(
                root,
                row["source"]["token"]
                if row["source"]["type"] == "candidate"
                else row["source"]["key"],
            )
            status = (
                "current"
                if current == row["source"] and sha(path) == row["sha256"]
                else "stale"
            )
        except (ValueError, OSError, KeyError):
            status = "missing"
        result.append({**row, "status": status})
    return {
        "file": PATH,
        "images": result,
        "product_updates": optional(root, "analysis/feature_updates.json"),
        "current": sum(row["status"] == "current" for row in result),
        "stale": sum(row["status"] in ("missing", "stale") for row in result),
        "pending_import": sum(row["status"] == "pending_import" for row in result),
    }


def note_image(
    root,
    source,
    facts,
    uncertain,
    evidence,
    update=False,
    *,
    origin=None,
    form=None,
    match=None,
    use=None,
    trust=None,
):
    require(bool(evidence.strip()), "record visible evidence")
    if root.name == ".intake" and (root / "issued.json").exists():
        require(
            source in read(root / "issued.json")
            and re.fullmatch(
                r"(self_photos|supplier_photos|competitor_refs)/[a-f0-9]{64}", source
            ),
            "unknown intake image",
        )
        content_hash = source.split("/")[1]
        identity = {"type": "intake", "key": source}
    else:
        path, identity = target(root, source)
        content_hash = sha(path)
    clean = {}
    for item in facts:
        require(isinstance(item, str) and "=" in item, "facts use field=value")
        key, value = item.split("=", 1)
        require(
            FIELD.fullmatch(key) and isinstance(value, str) and value.strip(),
            "facts use field=value",
        )
        clean[key] = value.strip()
    unknown = list(dict.fromkeys(uncertain))
    changed_keys = {canonical(k) for k in clean}
    unknown_keys = {canonical(k) for k in unknown}
    require(len(changed_keys) == len(clean), "record one name per attribute")
    classify = any(v is not None for v in (origin, form, match, use, trust))
    require(all(FIELD.fullmatch(key) for key in unknown), "invalid uncertain field")
    require(
        not changed_keys.intersection(unknown_keys),
        "a field cannot be both observed and uncertain",
    )
    file = root / PATH
    data = read(file) if file.exists() else {"version": 1, "images": []}
    matches = [
        i
        for i, row in enumerate(data["images"])
        if row["source"] == identity and row["sha256"] == content_hash
    ]
    if matches and not update:
        row = data["images"][matches[-1]]
        return {"already_recorded": True, "file": PATH, "image": row}
    require(
        clean or unknown or (matches and classify),
        "record a visible fact or uncertain field",
    )
    row = {
        "source": identity,
        "sha256": content_hash,
        "facts": clean,
        "uncertain": unknown,
        "evidence": evidence.strip(),
    }
    if matches:
        index = matches[-1]
        prior = data["images"][index]
        prior_facts = {
            k: v
            for k, v in prior["facts"].items()
            if canonical(k) not in changed_keys | unknown_keys
        }
        prior_facts.update(clean)
        row["facts"] = prior_facts
        row["uncertain"] = [
            key
            for key in dict.fromkeys([*prior["uncertain"], *unknown])
            if canonical(key) not in changed_keys
        ]
        row["evidence"] = " | ".join(
            dict.fromkeys([prior["evidence"], evidence.strip()])
        )
        if "classification" in prior and not classify:
            spec = prior["classification"]
            # A changed observation needs a fresh judgement before reuse.
            row["classification"] = dict(
                spec,
                trust=[
                    k
                    for k in spec["trust"]
                    if k not in unknown and prior["facts"].get(k) == row["facts"].get(k)
                ],
            )
        data["images"][index] = row
    else:
        data["images"].append(row)
    if classify:
        row["classification"] = classification(
            source, row, origin, form, match, use, trust
        )
    save(file, data)
    return {"already_recorded": False, "file": PATH, "image": row}
