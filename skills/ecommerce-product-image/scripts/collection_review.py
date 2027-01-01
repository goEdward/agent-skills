"""Cross-platform series board with file-bound manual review decisions."""

from math import ceil

from market_units import labels_for
from PIL import Image, ImageDraw, ImageFont
from project import config, digest, job, picture, read, require, save
from studio import check

WEIGHTS = {
    "identity": 30,
    "cohesion": 20,
    "appeal": 15,
    "composition": 15,
    "coverage": 10,
    "mobile": 10,
}


CHECKS = (
    "same_product",
    "consistent_finish",
    "distinct_scenes",
    "prop_leakage_checked",
    "buyer_questions",
    "competitive_quality",
)


def board(root):
    plan = read(root / "analysis/image_plan.json")
    slots = plan["shots"]
    require(slots, "empty plan")
    weights = WEIGHTS.copy()
    if all(row.get("use_style") is False for row in slots.values()):
        weights["identity"] += weights.pop("cohesion")
    dest = root / "reports/collection"
    dest.mkdir(parents=True, exist_ok=True)
    cols = min(4, len(slots))
    sheet = Image.new("RGB", (cols * 390, ceil(len(slots) / cols) * 420), "#fcf8f5")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=20)
    data = {}
    cache = {}
    from aplus import selected_mobile, shared_slots

    shared = shared_slots(slots)
    for i, slot in enumerate(slots):
        _, row = job(root, slot, cache=cache)
        x, y = i % cols * 390 + 10, i // cols * 420 + 8
        draw.text((x, y + 370), slot, fill="#56242b", font=font)
        path = root / "candidates/selection" / f"{slot}.jpg"
        if not path.is_file():
            data[slot] = None
            draw.text((x + 120, y + 160), "Pending", fill="#80675c", font=font)
            continue
        report = check(path)
        if report["size"] != row["size"]:
            report["errors"].append("size")
        if (
            row.get("require_white_background") or row["kind"] in ("main", "white")
        ) and report["border_white"] < 1:
            report["errors"].append("nonwhite border")
        if slot in shared:
            mobile = check(selected_mobile(root, slot, path))
            if mobile["errors"] or mobile["size"] != [600, 450]:
                report["errors"].append("mobile")
            report["mobile_sha256"] = mobile["sha256"]
        data[slot] = report
        im = picture(path).convert("RGB")
        im.thumbnail((370, 370), Image.Resampling.LANCZOS)
        sheet.paste(im, (x + (370 - im.width) // 2, y + (370 - im.height) // 2))
    overview = sheet.copy()
    overview.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
    from recovery import review_jpeg

    (dest / "overview.jpg").write_bytes(review_jpeg(overview, 300_000))
    from recovery import optional

    features = optional(root, "analysis/feature_updates.json")
    decisions = optional(root, "analysis/decisions.json")
    cfg = config(root)
    labels = {
        k: labels_for(v, cfg) for k, v in slots.items() if v.get("approved_labels")
    }
    key = digest(
        [
            list(slots),
            cfg["market"],
            labels,
            plan,
            features,
            decisions,
            {k: v["sha256"] if v else None for k, v in data.items()},
            *(
                [{k: data[k]["mobile_sha256"] if data[k] else None for k in shared}]
                if shared
                else []
            ),
        ]
    )
    f = dest / (key + ".review.json")
    if not f.exists():
        save(
            f,
            {
                "id": key,
                "market": cfg["market"],
                "expected_labels": labels,
                "scores": dict.fromkeys(weights),
                "collection": dict.fromkeys(CHECKS) if len(slots) > 1 else {},
                "features": dict.fromkeys(features),
                "notes": "",
                "items": {
                    k: {"identity": None, "facts": None, "style": None, "evidence": ""}
                    for k in slots
                },
            },
        )
    review = read(f)
    require(review["id"] == key and set(review["items"]) == set(slots), "wrong review")
    issues = []
    for section, keys in (
        (
            "collection",
            CHECKS if len(slots) > 1 else (),
        ),
        ("features", features),
    ):
        for name in keys:
            if review.get(section, {}).get(name) is not True:
                issues.append(section + "." + name)
    seen = {}
    for slot, report in data.items():
        if report:
            checksum = report["sha256"]
            if slots[slot]["kind"] != "a-plus":
                if checksum in seen:
                    issues.append("duplicate:" + seen[checksum] + "/" + slot)
                seen[checksum] = slot
    for k, v in data.items():
        item = review["items"][k]
        if (
            not v
            or v["errors"]
            or not item["evidence"].strip()
            or not all(item[t] is True for t in ("identity", "facts"))
            or (slots[k].get("use_style", True) and item["style"] is not True)
        ):
            issues.append(k)
    values = review["scores"]
    require(
        set(values) == set(weights)
        and all(
            v is None or (type(v) == int and 0 <= v <= 100) for v in values.values()
        ),
        "invalid scores",
    )
    total = (
        None
        if None in values.values()
        else sum(values[k] * w for k, w in weights.items()) / 100
    )
    passed = (
        not issues
        and total is not None
        and total >= 85
        and bool(review["notes"].strip())
    )
    summary = {
        "review": f.name,
        "score": total,
        "attention": issues,
        "status": "reviewed" if passed else "candidate",
    }
    save(dest / "result.json", {**summary, "files": data})
    return summary
