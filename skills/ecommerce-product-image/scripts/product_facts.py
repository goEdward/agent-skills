"""Resolve evidence locally and bind structured facts to shot copy before localization."""

import re

from project import FIELDS, require

CORE = (
    "shape",
    "width",
    "height",
    "length",
    "depth",
    "dimensions",
    "size",
    "aspect",
    "material",
    "color",
    "texture",
    "component_count",
    "print_direction",
    "side_finishes",
    "construction",
)

IDENTITY = CORE + (
    "weight",
    "capacity",
    "pattern",
    "pack_count",
    "connections",
    "components",
    "holes",
    "print",
    "text",
    "markings",
    "contour",
    "thickness",
    "structure",
    "reflectance",
    "ports",
    "openings",
    "buttons",
    "logo",
    "package",
    "accessories",
)


COUNT = "component_count"
MEASURED = {
    "width",
    "height",
    "depth",
    "length",
    "dimensions",
    "size",
    "thickness",
    "weight",
    "capacity",
}
INDEPENDENT = MEASURED | {"material", "composition", "performance", "pack_count"}
ALIASES = {"count": COUNT, "quantity": COUNT}


def canonical(key):
    return ALIASES.get(key, key)


def normalized(value):
    return " ".join(str(value).casefold().split())


def unique(mapping):
    """Old projects sometimes store two spellings. Never choose by JSON order."""
    result = {}
    for name, value in mapping.items():
        key = canonical(name)
        require(
            key not in result or normalized(result[key]) == normalized(value),
            f"conflicting aliases for {key}",
        )
        result[key] = value
    return result


def resolve(confirmed, observed, updates=None):
    """Return public facts and unresolved contradictions, never evidence/notes."""
    facts = unique(observed)
    conflicts = {}
    allowed = set(FIELDS) | set(IDENTITY) | MEASURED
    for key, value in unique(confirmed).items():
        if (
            key not in allowed
            or not isinstance(value, (str, int, float))
            or not str(value).strip()
        ):
            continue
        if key in facts and normalized(facts[key]) != normalized(value):
            conflicts[key] = {"photo": facts[key], "user": value}
        facts[key] = value
    for key, change in unique(updates or {}).items():
        facts.pop(key, None)
        if change["source"] == "user":
            conflicts.pop(key, None)
        if change["status"] == "confirmed":
            facts[key] = change["value"]
    return facts, conflicts


FIELD_REF = re.compile(r"\{([a-z][a-z0-9_.-]{0,63})\}")
PIECES = re.compile(
    r"(?<![\d.,])([0-9]+)\s*[-–]?\s*(?:pieces?\b|pcs?\b|pack\b|units?\b|件|个|只|枚|片|套)|(?:pack of|数量|件数)\s*[:：]?\s*([0-9]+)",
    re.IGNORECASE,
)
AXES = {"宽度": "width", "高度": "height", "深度": "depth", "长度": "length"}
AXIS = re.compile(
    r"(\bwidth|\bheight|\bdepth|\blength|宽度|高度|深度|长度)\s*[:：=]?\s*$",
    re.IGNORECASE,
)
COPY_FIELDS = (
    "objective",
    "scene",
    "layout",
    "art_direction",
    "repair",
    "camera",
    "lighting",
    "source_role",
    "edit",
    "variant_direction",
    "approved_labels",
    "measurement_lines",
    "roles",
    "headline",
    "body",
    "alt",
)


def bind_copy(row, state):
    """Resolve only product placeholders in displayed text. Never format paths or tokens."""
    from market_units import ALIASES as UNIT_NAMES
    from market_units import MEASURE, UNITS, US, localize

    facts = state["facts"]
    updates = state.get("updates", {})
    expected = re.fullmatch(
        r"(\d+)(?:\s*(?:pcs?|pieces?|件|个))?",
        str(facts.get(COUNT, "")).strip(),
        re.IGNORECASE,
    )

    def comparable(raw, config):
        return "".join(localize(str(raw), config).casefold().split())

    def field(match):
        key = canonical(match[1])
        require(key in facts, f"resolve {{{key}}} or remove the claim")
        return str(facts[key])

    def bind(value, path):
        if isinstance(value, list):
            return [bind(item, path) for item in value]
        if isinstance(value, dict):
            return {k: bind(v, path + "." + k) for k, v in value.items()}
        if not isinstance(value, str):
            return value
        text = FIELD_REF.sub(field, value)
        if COUNT in facts or COUNT in updates:
            if (
                path.startswith("revision.changes.")
                and canonical(path.split(".", 2)[-1]) == COUNT
                and text.strip().isdigit()
            ):
                require(
                    expected and int(expected[1]) == int(text),
                    f"review {path}: stale quantity",
                )
            for match in PIECES.finditer(text):
                require(
                    expected and int(expected[1]) == int(match[1] or match[2]),
                    f"review {path}: stale or unverified quantity, use {{component_count}}",
                )
        for match in MEASURE.finditer(text):
            axis = AXIS.search(text[: match.start()])
            unit = UNIT_NAMES[match["unit"].casefold()]
            if axis:
                name = axis[1].lower()
                keys = {AXES.get(name, name)}
                if not keys.intersection(facts) and not keys.intersection(updates):
                    continue
            elif (
                path == "approved_labels"
                and text.strip() == match[0]
                and UNITS[unit][0] == "length"
                and updates.keys() & set(AXES.values())
            ):
                keys = set(AXES.values()) | {"thickness", "size", "dimensions"}
            else:
                continue
            config = {"market": "US" if unit in US else "DE"}

            require(
                any(
                    comparable(facts[k], config) == comparable(match[0], config)
                    for k in keys
                    if k in facts
                ),
                f"review {path}: stale or unverified measurement, use the current field",
            )
        return text

    result = dict(row)
    for key in COPY_FIELDS:
        if key in row:
            result[key] = bind(row[key], key)
    if "revision" in row:
        rev = dict(row["revision"])
        for k in ("changes", "keep"):
            if k in rev:
                rev[k] = bind(rev[k], "revision." + k)
        result["revision"] = rev
    if "fact_keys" in row:
        result["fact_keys"] = [canonical(k) for k in row["fact_keys"]]
    return result
