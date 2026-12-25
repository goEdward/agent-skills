"""Conservative checks on normalized evidence. Semantic review still belongs to the writer."""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

import validate_final as vf

# Lengths only. Never silently convert mass to volume, ratings, or model numbers.
MM = {key: Decimal(scale) for key, scale in
      {"mm": "1", "cm": "10", "m": "1000", "in": "25.4", "ft": "304.8"}.items()}
DIMENSION_PREFIX = re.compile(r"(?<![\w.,])((?:\d+(?:[.,]\d+)?\s*[x×*]\s*){1,2})$", re.I)
AXES = {"wide": "w", "width": "w", "breit": "w", "breite": "w",
        "long": "l", "length": "l", "lang": "l", "länge": "l",
        "high": "h", "height": "h", "hoch": "h", "höhe": "h"}
AXIS = re.compile(r"\s*(" + "|".join(AXES) + r")\b", re.I)


def quantities(text, market):
    """Expand shared trailing units and retain dimension order and explicit axes."""
    text = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", " × ", text)
    out = []
    for m in vf.extract_measurement_matches(text, market):
        unit = vf.canonical_unit(m[2])
        prefix = DIMENSION_PREFIX.search(text[:m.start(1)]) if unit in MM else None
        parts = re.findall(r"\d+(?:[.,]\d+)?", prefix[1]) if prefix else []
        axis = AXIS.match(text[m.end():]) if not parts else None
        for part in [*parts, m[1]]:
            number = Decimal(vf.normalize_numeric_token(part, market))
            out.append((number, unit, AXES[axis[1].lower()] if axis else ""))
    return out


def equivalent(source, rendered):
    value, unit, axis = source
    shown, output_unit, label = rendered
    if axis and label and axis != label:
        return False
    if unit == output_unit:
        return value == shown
    if unit not in MM or output_unit not in MM:
        return False
    exact = value * MM[unit] / MM[output_unit]
    step = Decimal(1).scaleb(shown.as_tuple().exponent)
    # A coarse whole-foot rounding must not turn a shorter item into a larger size.
    return (abs(exact - shown) <= abs(exact) / 100
            and exact.quantize(step, rounding=ROUND_HALF_UP) == shown)


def consistent(source, display):
    if source == display or not source or not display:
        return True
    # Repeated dimensions may be shown once in each unit system.
    for unit in {v[1] for v in display}:
        group = [v for v in display if v[1] == unit]
        if unit in MM and len(group) > 1 and len(source) > 1:
            if not any(all(equivalent(a, b) for a, b in zip(source[i:], group))
                       for i in range(len(source) - len(group) + 1)):
                return False
        elif not all(any(equivalent(a, b) for a in source) for b in group):
            return False
    return True


def centered_drop(length, example, market):
    """Example contains one table length and one rounded drop, in reading order."""
    pair = quantities(example, market)
    if len(pair) != 2 or any(unit not in MM or n <= 0 for n, unit, _ in pair):
        return False
    table, drop = pair
    expected = (length - table[0] * MM[table[1]]) / (2 * MM[drop[1]])
    return expected > 0 and expected.quantize(
        Decimal(1).scaleb(drop[0].as_tuple().exponent), rounding=ROUND_HALF_UP
    ) == drop[0]


def check_drop(raw, facts, market):
    base = facts.get(str(raw.get("length_field", "")))
    if not base or base.get("basis") != "target" or base.get("target_conflict"):
        return False
    source = quantities(str(base.get("target", "")), market)
    lengths = [q for q in source if q[2] == "l" and q[1] in MM]
    if not lengths or not all(equivalent(lengths[0], q) for q in lengths[1:]):
        return False
    value, unit, _ = lengths[0]  # Calculate from the original, never its rounded conversion.
    for text in raw["listing_matches"].values():
        if not re.search(r"\b(?:about|approximately|approx|ca|etwa|rund)\b", text, re.I):
            return False
        if not centered_drop(value * MM[unit], text, market):
            return False
    return True


# These additions often hide in a longer mapped sentence. Each needs its own
# matching source meaning, including when added only in the translation.
CLAIMS = [
    r"\b(?:manually measured|measured by hand|manuell gemessen|von Hand gemessen)\b|手[工动]测量",
    r"\b(?:non[- ]?shedding|shed[- ]?free|won['’]t shed|does not shed|fusselt nicht)\b|不掉[粉毛]",
    r"\b(?:wrinkle[- ]?(?:free|resistant)|knitterfrei\w*)\b|抗皱|免熨",
    r"\b(?:fade[- ]?resistant|fadeproof|colorfast|farbecht\w*)\b|不褪色|抗褪色",
    r"\b(?:machine washable|machine wash|maschinenwaschbar\w*)\b|机洗",
    r"\b(?:hand wash|handwäsche)\b|手洗",
    r"\b(?:(?:stitched|hemmed|sewn) edges?|(?:genäht|gesäumt)\w* Kanten?)\b|缝制包边|缝边|锁边",
    r"\b(?:reusable|wiederverwendbar\w*)\b|可重复使用",
    r"\b(?:nylon\w*)\b|锦纶|尼龙",
    r"\b(?:polyester\w*)\b|(?<!共)聚酯|涤纶",
]
PATTERNS = [re.compile(p, re.I) for p in CLAIMS]


def review_fields(final, claims):
    market = final["marketplace"]
    full = final["scope"] == "full_listing"
    source = vf.translated_field_values(final, full)
    zh = vf.translated_field_values(final["translations"], full)
    active = [item for group in ("a_claims", "b_claims") for item in claims[group]
              if item["status"] in {"temporary_use", "confirmed_use", "adjusted_use"}]
    for field, text in source.items():
        mapped = [c for c in active if field in c["location_matches"]]
        # An isolated inch suffix must not become the preposition in "in blue"
        # when another claim (e.g. color) follows the dimensions in the audit.
        supported = [q for c in mapped for q in quantities(c["location_matches"][field], market)]
        if any(not any(q[:2] == value[:2] for value in supported)
               for q in quantities(text, market)):
            yield field, "unmapped measurement"
        for pattern in PATTERNS:
            for content, key in ((text, "location_matches"), (zh.get(field, ""), "translation_location_matches")):
                for hit in pattern.finditer(content):
                    if not any(pattern.search(c.get(key, {}).get(field, ""))
                               and pattern.search(c.get("evidence_text", c["claim"]))
                               and c.get("basis") not in ("image", "consensus", "calculation") for c in mapped):
                        yield field, f"verify or remove unsupported wording {hit[0]!r}"
                        break


def overlap(claims):
    """Editorial signals only. Important purchase information may merit repetition."""
    seen = set()
    for field in ("Title", "Product Highlights", "Bullet 1", "Bullet 2"):
        here = {c["id"] for group in ("a_claims", "b_claims") for c in claims[group]
                if c["status"] in {"temporary_use", "confirmed_use", "adjusted_use"}
                and field in c["location_matches"]}
        if here and here <= seen:
            yield field, "Mapped facts already appear earlier. Check for a distinct buyer benefit."
        seen.update(here)
