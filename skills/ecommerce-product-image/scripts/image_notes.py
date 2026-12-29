"""Persistent, content-bound visual observations for private image projects."""

import re

from project import asset, read, require, save, sha
from recovery import candidate, optional

FIELD = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
PATH = "analysis/visual_observations.json"


def target(root, source):
    if re.fullmatch("[a-f0-9]{64}", source):
        record = optional(root, "logs/live.json").get(source)
        require(record is not None, "unknown candidate token")
        path = candidate(root, source, record)
        return path, {"type": "candidate", "token": source, "slot": record["slot"]}
    manifest = optional(root, "analysis/asset_manifest.json")
    require(source in manifest.get("files", {}), "unknown project image key")
    state = {
        "hashes": {source: manifest["files"][source]["sha256"]},
        "rights": optional(root, "rights.json"),
    }
    path = asset(root, state, source, "reference")
    return path, {"type": "asset", "key": source}


def list_notes(root):
    data = optional(root, PATH)
    result = []
    for row in data.get("images", []):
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
        "current": sum(row["status"] == "current" for row in result),
        "stale": sum(row["status"] != "current" for row in result),
    }


def note_image(root, source, facts, uncertain, evidence, update=False):
    require(bool(evidence.strip()), "record visible evidence")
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
    require(bool(clean or unknown), "record a visible fact or uncertain field")
    require(all(FIELD.fullmatch(key) for key in unknown), "invalid uncertain field")
    require(
        not set(clean).intersection(unknown),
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
        prior_facts = dict(prior["facts"])
        prior_facts.update(clean)
        row["facts"] = prior_facts
        row["uncertain"] = [
            key
            for key in dict.fromkeys([*prior["uncertain"], *unknown])
            if key not in row["facts"]
        ]
        row["evidence"] = " | ".join(
            dict.fromkeys([prior["evidence"], evidence.strip()])
        )
        data["images"][index] = row
    else:
        data["images"].append(row)
    save(file, data)
    return {"already_recorded": False, "file": PATH, "image": row}
