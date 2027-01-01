"""Local A+ outline, per-module layouts and first pass counts."""

from project import read, require

SPLIT = {"side-copy", "columns", "steps", "spread"}
LAYOUTS = SPLIT | {"center", "scene", "closeup"}
PEOPLE = ("synthetic", "real", "none", "illustration", "unknown")


def outline_rows(root):
    rows = read(root / "analysis/aplus-outline.json")
    require(isinstance(rows, list) and 1 <= len(rows) <= 7, "provide 1–7 ordered A+ panels")
    seen = set()
    for row in rows:
        require(isinstance(row, dict), "invalid A+ panel")
        for key in ("question", "takeaway", "evidence", "visual", "layout"):
            require(isinstance(row.get(key), str) and row[key].strip(), "each panel needs a question, takeaway, evidence, visual and layout")
        require(row["layout"] in LAYOUTS, "invalid A+ layout")
        require(row.get("people", "unknown") in PEOPLE, "invalid people status")
        for key in ("question", "takeaway"):
            value = (key, " ".join(row[key].casefold().split()))
            require(value not in seen, "merge repeated A+ questions or takeaways")
            seen.add(value)
        if "motifs" in row:
            motifs = row["motifs"]
            require(isinstance(motifs, list) and motifs and all(isinstance(m, str) and m.strip() for m in motifs), "list visible motifs")
            names = [m.strip().casefold() for m in motifs]
            require(len(set(names)) == len(names) or (isinstance(row.get("repeat_reason"), str) and row["repeat_reason"].strip()), "document evidence for intentional repeated motifs")
    return rows


def design(root, modules, tier, *, separate=False, outline=False):
    from project import HOME

    catalog = read(HOME / "templates/aplus.json")[tier]
    require(not outline or (not modules and tier == "premium" and not separate), "outline defines premium full modules and their device layouts")
    rows = outline_rows(root) if outline else []
    modules = modules or (["full"] * (len(rows) or 4) if tier == "premium" else ["header", "three", "overlay"])
    require(not rows or len(modules) == len(rows), "A+ outline size mismatch")
    result = []
    for index, name in enumerate(modules):
        require(name in catalog, "unknown module for tier")
        tpl = catalog[name]
        card = rows[index] if rows else {}
        shared = "mobile" in tpl and not separate and card.get("layout") not in SPLIT
        result.append((name, tpl, shared, card))
    return result


def estimate(root, modules, tier, **options):
    from providers.task import usage

    items = design(root, modules, tier, **options)
    counts = [tpl["count"] * (1 + int("mobile" in tpl and not shared)) for _, tpl, shared, _ in items]
    requests = sum(counts)
    files = sum(tpl["count"] * (1 + int("mobile" in tpl)) for _, tpl, _, _ in items)
    task = usage(root)
    available = task["available"]
    return {
        "modules": len(items),
        "requests_by_module": counts,
        "first_pass_requests": requests,
        "files": files,
        "budget": task,
        "gap": None if available is None else max(0, requests - available),
        "submitted": False,
    }
