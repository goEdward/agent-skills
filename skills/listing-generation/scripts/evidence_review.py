"""Conservative checks on normalized evidence. Semantic review still belongs to the writer."""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

import kwfreq
import validate_final as vf

# Compare lengths and masses independently. Never convert mass to volume.
MM = {key: Decimal(scale) for key, scale in
      {"mm": "1", "cm": "10", "m": "1000", "in": "25.4", "ft": "304.8"}.items()}
MASS = {key: Decimal(scale) for key, scale in
        {"mg": "0.001", "g": "1", "kg": "1000", "oz": "28.349523125",
         "lb": "453.59237"}.items()}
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
    scales = next((table for table in (MM, MASS) if unit in table and output_unit in table), None)
    if scales is None:
        return False
    exact = value * scales[unit] / scales[output_unit]
    step = Decimal(1).scaleb(shown.as_tuple().exponent)
    # A coarse whole-foot rounding must not turn a shorter item into a larger size.
    return (abs(exact - shown) <= abs(exact) / 100
            and exact.quantize(step, rounding=ROUND_HALF_UP) == shown)


def us_units_first(display):
    """Each metric length or mass must follow its corresponding US value."""
    customary = []
    for quantity in display:
        unit = quantity[1]
        if unit in {"ft", "in", "lb", "oz"}:
            customary.append(quantity)
        elif unit in MM or unit in MASS:
            for i, previous in enumerate(customary):
                # Either system may supply the original, unrounded measurement.
                if equivalent(quantity, previous) or equivalent(previous, quantity):
                    customary.pop(i)
                    break
            else:
                return False
    return True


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
    r"\b(?:machine[ -]wash(?:able|ing)?|maschinenwaschbar\w*|maschinenwäsche)\b|机洗",
    r"\b(?<!machine[ -])(?<!hand[ -])(?:washable|waschbar\w*)\b|水洗",
    r"(?a:\bbluetooth(?![a-z]))|蓝牙",
    *(rf"(?a:\b{system}\b)" for system in
      (r"chrome[ -]?os", r"mac[ -]?os", "ipados", "ios", "android", "linux")),
    r"\b(?:silent|geräuschlos\w*)\b|静音",
    r"\b(?:beech(?:wood)?|buchenholz\w*)\b|榉木",
    r"\b(?:hand[ -]wash(?:able|ing)?|handwäsche)\b|手洗",
    r"\b(?:(?:stitched|hemmed|sewn) edges?|(?:genäht|gesäumt)\w* Kanten?)\b|缝制包边|缝边|锁边",
    r"\b(?:reusable|wiederverwendbar\w*)\b|可重复使用",
    r"\b(?:nylon\w*)\b|锦纶|尼龙",
    r"\b(?:polyester\w*)\b|(?<!共)聚酯|涤纶",
]
PATTERNS = [re.compile(p, re.I) for p in CLAIMS]


POLAR_FEATURES = PATTERNS + [re.compile(r"\b(?:adjustable|verstellbar\w*)\b|可?调节", re.I)]


def _anchors(text):
    """Normalize ordinary inflections without deriving support from unrelated fields."""
    words = kwfreq.tokens(re.sub(r"['’]s\b", "s", str(text), flags=re.I))
    for word in words:
        if word != "not" and word in kwfreq.STOP:
            continue
        if word in vf.COUNT_WORDS:
            yield str(vf.COUNT_WORDS[word])
        elif word in ("decorations", "decoration"):
            yield "decor"
        elif word.endswith("ies") and len(word) > 4:
            yield word[:-3] + "y"
        elif len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us")) and word.isalpha():
            yield word[:-1]
        else:
            yield word


_EXCLUDED_BEFORE = re.compile(
    r"\b(?:no|without|ohne|kein\w*|nicht|not(?: contain| include)?) (?:led |aa |aaa )?$")
_EXCLUDED_AFTER = re.compile(
    r" (?:required |needed |benötigt |erforderlich |betrieben )?(?:not (?:included|supplied|provided)|"
    r"(?:lieferumfang )?nicht (?:lieferumfang )?(?:enthalten|mitgeliefert|inbegriffen))\b")


def _source_support(part, sources):
    # Require one phrase in source order. A nearby count cannot supply a different unit.
    phrase = " ".join(_anchors(part))
    if not phrase:
        return False
    match = re.compile(r"(?<!\S)" + re.escape(phrase) + r"(?!\S)")
    supported = False
    for line, words in sources:
        for hit in match.finditer(words):
            if (_EXCLUDED_BEFORE.search(words[:hit.start()])
                    or _EXCLUDED_AFTER.match(words, hit.end())):
                return False  # A separate mention cannot override an explicit exclusion.
            if not contradicts(str(part), line, compare_counts=False):
                supported = True
    return supported


def supported_by(value, profile, bullets, market="US", *, anchor_cache=None):
    """Check a common value against each original listing, not its generated summary."""
    sources = [profile.get("title", ""), profile.get("highlights", ""), *bullets]
    if type(value) is int:
        sources = [vf._strip_latin_non_count_specs(line, market) for line in sources]
    # Key by the actual text after count-specific masking. Never retain seller input across runs.
    cache = {} if anchor_cache is None else anchor_cache
    for line in sources:
        if line not in cache:
            cache[line] = " ".join(_anchors(line))
    normalized = [(line, cache[line]) for line in sources]
    return all(_source_support(part, normalized) for part in (value if isinstance(value, list) else [value]))


def _key(text):
    return " ".join(str(text).casefold().split()).rstrip(".。")


def confirmed_scope(claim):
    """Only the approved bilingual excerpts may authorize regulated wording."""
    original = _key(claim["claim"])
    chinese = _key(claim["claim_zh"])
    return (_key(claim.get("evidence_text", claim["claim"])) == original
            and all(_key(v) == original for v in claim["location_matches"].values())
            and all(_key(v) == chinese for v in claim["translation_location_matches"].values()))


COLORS = [re.compile(r"\b(?:" + en + "|(?:" + de + r")(?:e[nrms]?)?)\b|" + zh, re.I)
          for en, de, zh in (
              ("black", "schwarz", "黑"), ("white", "weiß|weiss", "白"),
              ("red", "rot", "(?<!粉)红"), ("pink", "rosa|pink", "粉色|粉红"),
              ("blue", "blau", "蓝"), ("green", "grün", "绿"),
              ("yellow", "gelb", "黄"), ("gr[ae]y", "grau", "灰"),
              ("brown", "braun", "棕|褐"), ("purple", "lila|violett", "紫"))]
NEGATED = re.compile(r"(?:\b(?:no|not|non|never|without|nicht|kein\w*|ohne)[\s-]+"
                     r"(?:(?:(?:suitable|designed|recommended) for|have|include|support|for|für)\s+)?"
                     r"(?:(?:a|an|the|die|das|den)\s+)?|"
                     r"(?:不|无|非|禁止|不可|不支持|不能|请勿|勿)\s*)$", re.I)


# Compare compact model codes across the whole field so overlapping mappings
# (e.g. brand and color in the same title) do not require duplicate evidence.
MODEL_CODE = re.compile(r"\b[a-z]{1,6}\d{2,}[a-z]?\b", re.ASCII)


def _polarities(pattern, text):
    return {bool(NEGATED.search(text[:m.start()])) for m in pattern.finditer(text)}


def count_value(text, market):
    """Read a single explicit count, never a dimension, capacity or model suffix."""
    text = vf._strip_translated_measurements(vf.expand_dimensions(text, market), market)
    text = vf._strip_latin_non_count_specs(text, market).strip()
    match = re.match(r"^(?:pack of |set of |每包\s*)?(\d+|[一二两三四五六七八九十]|[a-zäöüß]+)(?!\d|[.,]\d)", text, re.I)
    if not match:
        return None
    word = match[1].casefold()
    if word.isdigit():
        return int(word) if not re.match(r"[a-z]", text[match.end():], re.I) else None
    if word not in vf.INDEFINITE_ARTICLE_WORDS:
        return vf.COUNT_WORDS.get(word, vf.ZH_COUNT_WORDS.get(word))
    return None


def link_count(component, facts, market):
    """Derive linked counts from the SKU. Cross-check older named quantities too."""
    aliases = [term for k in ("source_singular", "source_plural")
               for term in (vf.string_list(component.get(k, [])) or [])]
    if "count_field" in component:
        key = component["count_field"]
        fact = facts.get(key) if isinstance(key, str) else None
        if (not fact or fact["basis"] != "target" or fact.get("strategy") != "min_count"
                or not any(vf.phrase_found(span, alias, "phrase")
                           for span in fact["listing_matches"].values() for alias in aliases)):
            return "count_field requires a target count mapped to this component"
        if component.setdefault("count", fact["target"]) != fact["target"]:
            return f"{key}: count disagrees with target"
    for key, fact in facts.items():
        if fact["basis"] == "target" and isinstance(fact["target"], str):
            counts = vf.latin_counts_near_terms(fact["target"], aliases, include_articles=False, marketplace=market)
            if any(n != component.get("count") for n in counts):
                return f"{key}: component quantity disagrees with target"
    return None


def contradicts(source, rendering, market="US", *, compare_counts=True):
    first = {p for p in COLORS if p.search(source)}
    second = {p for p in COLORS if p.search(rendering)}
    if first and second and first.isdisjoint(second):
        return True
    if compare_counts:
        count = count_value(source, market)
        if count is not None and count_value(rendering, market) not in (None, count):
            return True
    for pattern in POLAR_FEATURES:
        if pattern.search(source) and _polarities(pattern, rendering) - _polarities(pattern, source):
            return True
    return False


def review_fields(final, claims):
    market = final["marketplace"]
    full = final["scope"] == "full_listing"
    source = vf.translated_field_values(final, full)
    zh = vf.translated_field_values(final["translations"], full)
    active = [item for group in ("a_claims", "b_claims") for item in claims[group]
              if item["status"] in {"temporary_use", "confirmed_use", "adjusted_use"}]
    for item in active:
        if item.get("group") == "B" and not confirmed_scope(item):
            yield next(iter(item["location_matches"]), ""), f"{item['id']}: use only the confirmed bilingual scope"
    for field, text in source.items():
        mapped = [c for c in active if field in c["location_matches"]]
        for c in mapped:
            if not c.get("basis") or c["basis"] == "calculation":
                continue
            original = c["evidence_text"]
            span = c["location_matches"][field]
            translated = c["translation_location_matches"].get(field, "")
            if (contradicts(original, span, market) or contradicts(span, translated, market)
                    or contradicts(original, translated, market)):
                yield field, f"{c['id']}: check color, quantity and polarity against the source"
        # An isolated inch suffix must not become the preposition in "in blue"
        # when another claim (e.g. color) follows the dimensions in the audit.
        supported = [q for c in mapped for q in quantities(c["location_matches"][field], market)]
        displayed = quantities(text, market)
        if market == "US" and not us_units_first(displayed):
            yield field, "show the US length or weight first, with optional metric equivalent"
        if any(not any(q[:2] == value[:2] for value in supported) for q in displayed):
            yield field, "unmapped measurement"
        codes = set(MODEL_CODE.findall((text + " " + zh.get(field, "")).casefold()))
        if codes:
            supported_codes = {code for c in mapped for code in
                               MODEL_CODE.findall(c.get("evidence_text", c.get("claim", "")).casefold())}
            for code in sorted(codes - supported_codes):
                yield field, f"verify model code {code} against the source"
        for pattern in PATTERNS:
            for content, key in ((text, "location_matches"), (zh.get(field, ""), "translation_location_matches")):
                for hit in pattern.finditer(content):
                    polarity = bool(NEGATED.search(content[:hit.start()]))
                    if not any(polarity in _polarities(pattern, c.get(key, {}).get(field, ""))
                               and polarity in _polarities(pattern, c.get("evidence_text", c["claim"]))
                               and c.get("basis") not in ("image", "consensus", "calculation") for c in mapped):
                        yield field, f"verify or remove unsupported wording {hit[0]!r}"
                        break


def overlap(claims):
    """Editorial signals only. Important purchase information may merit repetition."""
    seen = set()
    for field in ("Title", "Product Highlights", "Bullet 1", "Bullet 2", "Bullet 3", "Bullet 4", "Bullet 5"):
        here = {c["id"] for group in ("a_claims", "b_claims") for c in claims[group]
                if c["status"] in {"temporary_use", "confirmed_use", "adjusted_use"}
                and field in c["location_matches"]}
        if here and here <= seen:
            yield field, "Mapped facts already appear earlier. Check for a new answer or a necessary qualifier."
        seen.update(here)
