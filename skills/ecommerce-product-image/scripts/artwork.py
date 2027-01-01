"""Per-placement artwork instructions and review cues, with no image processing."""

from project import require
from source_review import allowed_fields


def placements(state, row):
    if "artwork" not in row:
        return []
    items = row["artwork"]
    require(
        isinstance(items, list) and items and row["route"] in ("C", "D"),
        "artwork needs a nonempty placement list and product photos",
    )
    refs = [row["source"], *row["roles"]]
    regions = set()
    views = {}
    result = []
    for item in items:
        require(
            isinstance(item, dict)
            and set(item) == {"source", "motif", "region", "source_view", "target_view"}
            and all(isinstance(v, str) and v.strip() for v in item.values()),
            "specify artwork source, motif, region, source_view and target_view",
        )
        key = item["source"]
        src = state.get("sources", {}).get(key, {})
        fields = allowed_fields(state, key)
        require(
            key in refs
            and (
                key.startswith(("self_photos/", "supplier_photos/"))
                or key in state.get("finished_paths", {})
            )
            and src.get("match") == "exact"
            and src.get("use") in ("product", "detail")
            and ("pattern" in fields or "markings" in fields),
            "use a trusted exact pattern or markings reference in this shot",
        )
        region = item["region"].strip().casefold()
        motif = item["motif"].strip()
        require(region not in regions, "give each artwork placement a unique region")
        regions.add(region)
        source, target = item["source_view"], item["target_view"]
        require(
            source == target == "original"
            or (
                source in ("paper", "applied")
                and target in ("paper", "applied")
                and "print_direction" in fields
            ),
            "use original for both views or verify paper/applied print_direction",
        )
        require(
            views.setdefault((key, motif.casefold()), source) == source,
            "conflicting source views: identify distinct source motifs or crops",
        )
        result.append(
            {
                "image": refs.index(key) + (2 if "revision" in row else 1),
                "region": item["region"].strip(),
                "motif": motif,
                "source_view": source,
                "target_view": target,
                "mirror": source != target,
            }
        )
    return result


def instructions(items, editing):
    lines = [
        (
            "Match each whole motif to its specified evidence image. Preserve internal "
            "spacing, overlap, outlines, color and lettering. Never flip the scene."
        ),
    ]
    if editing:
        lines.append(
            "These are checks only outside the requested changes. Keep those areas intact."
        )
    for p in items:
        action = (
            "mirror the motif horizontally once"
            if p["mirror"]
            else "keep its orientation"
        )
        lines.append(
            f"{p['region']}: Image {p['image']}, {p['motif']} "
            f"({p['source_view']} to {p['target_view']}): {action}."
        )
    if any(p["target_view"] == "applied" for p in items):
        lines.append(
            "In applied regions only, transfer the ink without backing or inventory codes."
        )
    if any(p["target_view"] == "paper" for p in items):
        lines.append(
            "On paper only, keep original codes upright and separate from the motif. Never invent codes."
        )
    return "\n".join(lines)


def checks(items):
    return [
        f"{p['region']} · {p['motif']} · 图 {p['image']} · "
        + ("相对源图水平镜像一次" if p["mirror"] else "保持源图方向")
        + (" · 仅墨层，无纸底和编号" if p["target_view"] == "applied" else "")
        + (" · 保留纸面编号方向" if p["target_view"] == "paper" else "")
        + " · 核对颜色、轮廓、文字和遮挡"
        for p in items
    ]
