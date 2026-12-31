#!/usr/bin/env python3
"""Measure English/German competitor keyword signals.

Modes
-----
pool:
    Group pasted terms and read-only CSV/XLSX exports before semantic selection.
    See references/traffic_keyword_selection.md for the JSON source format.

coverage:
    Discover unigram/bigram surface phrases across product blocks. This is an
    objective signal for title-differentiator analysis, not a semantic judge.

bullet:
    Count explicit candidate phrases across each competitor listing's Bullet
    Points. Report listing coverage, per-listing counts, non-zero median/mean,
    and a conservative suggested repetition range for the generated five
    bullets.

Portable command-line examples:
    python3 kwfreq.py coverage --target "target text" \
        --competitor "competitor one" --competitor "competitor two"

    py -3 kwfreq.py bullet --keyword "coffee distributor" \
        --competitor "all bullets from listing one" \
        --competitor "all bullets from listing two"

JSON file (`--file`) or stdin is also supported for long inputs (UTF-8, with or without BOM):
    python3 kwfreq.py --file kw_input.json
    py -3 -X utf8 kwfreq.py --file kw_input.json

    {
      "mode": "bullet",
      "keywords": ["coffee distributor"],
      "competitors": [
        ["listing 1 bullet 1", "listing 1 bullet 2"],
        ["listing 2 bullet 1", "listing 2 bullet 2"]
      ]
    }

Competitor entries in JSON may be strings or lists of bullet strings. In bullet
mode, pass Bullet Point text only; do not include titles or Item Highlights.
"""

from __future__ import annotations

import argparse
import json
import unicodedata
import math
import re
import statistics
import sys
from pathlib import Path
from typing import Iterable


# Keep decimal values (and adjoining model letters) in one keyword token.
# Otherwise 1.5 mm can satisfy 5 mm, or collide with the range 1-5 mm.
# Decimal punctuation must follow a digit, not join "handle,2" into one token.
# Exclude multiplication/division signs (U+00D7, U+00F7) from the Latin range
# while retaining German uppercase sharp S (ẞ, U+1E9E).
TOKEN_CLASS = r"0-9a-zA-ZÀ-ÖØ-öø-ɏẞ"
TOKEN_RE = re.compile(rf"[{TOKEN_CLASS}]+(?:(?<=\d)[.,][0-9]+[{TOKEN_CLASS}]*)*")
JOINED_UNIT_RE = re.compile(
    r"(?<=\d)(?=(?:mm|cm|ml|kg|oz|lbs?|in|ft|m|l|g)\b)",
    re.IGNORECASE,
)
STOP = {
    # English
    "the", "and", "for", "with", "from", "this", "that", "these", "those",
    "your", "you", "our", "are", "is", "was", "were", "have", "has", "had",
    "into", "onto", "over", "under", "than", "then", "when", "while", "can",
    "will", "not", "but", "its", "use", "using", "of", "to", "in", "on",
    "at", "by", "as", "a", "an", "or",
    # German
    "und", "oder", "der", "die", "das", "den", "dem", "des", "ein", "eine",
    "einer", "einem", "einen", "für", "fur", "mit", "von", "vom", "zur",
    "zum", "zu", "im", "in", "am", "an", "auf", "aus", "ist", "sind", "war",
    "waren", "wird", "werden", "als", "bei", "durch", "über", "uber", "unter",
    "diese", "dieser", "dieses", "ihre", "ihr", "sie",
}
MIN_LEN = 3


def tokens(text: str) -> list[str]:
    normalized = JOINED_UNIT_RE.sub(" ", unicodedata.normalize("NFC", text or ""))
    return [token.lower() for token in TOKEN_RE.findall(normalized)]


def is_content_token(token: str) -> bool:
    return (
        (len(token) >= MIN_LEN or any(char.isdigit() for char in token))
        and token not in STOP
    )


def discovery_phrases(text: str) -> set[str]:
    return set().union(*(_line_phrases(line) for line in text.splitlines()))


def _line_phrases(text: str) -> set[str]:
    raw_tokens = tokens(text)
    kept = [token for token in raw_tokens if is_content_token(token)]
    result = set(kept)
    result.update(
        f"{raw_tokens[index]} {raw_tokens[index + 1]}"
        for index in range(len(raw_tokens) - 1)
        if is_content_token(raw_tokens[index])
        and is_content_token(raw_tokens[index + 1])
    )
    return result


def flatten_competitor(value: object) -> str:
    if isinstance(value, list):
        return "\n".join(str(item) for item in value)
    return str(value or "")


def phrase_count(text: str, phrase: str) -> int:
    needle = tokens(phrase)
    if not needle:
        return 0
    width = len(needle)
    total = 0
    for segment in text.splitlines() or [text]:
        haystack = tokens(segment)
        total += sum(
            1
            for index in range(max(0, len(haystack) - width + 1))
            if haystack[index:index + width] == needle
        )
    return total


def exact_count(text: str, phrase: str) -> int:
    """Count the phrase itself without crossing punctuation or field boundaries."""
    text, phrase = (unicodedata.normalize("NFC", x) for x in (text, phrase))
    normalized_text = JOINED_UNIT_RE.sub(" ", text or "")
    # Share complete numeric/model tokens with keyword counting, including M2.5.
    parts = tokens(phrase)
    if not parts:
        return 0
    prefix = rf"(?<![{TOKEN_CLASS}])"
    suffix = rf"(?![{TOKEN_CLASS}])"
    if parts[0][0].isdigit():
        prefix += r"(?<!\d[.,])"
    if parts[-1][-1].isdigit():
        suffix += r"(?![.,]\d)"
    # Preserve internal apostrophes without letting a phrase cross clause boundaries.
    spelling = JOINED_UNIT_RE.sub(" ", phrase)
    spans = list(TOKEN_RE.finditer(spelling))
    pattern = prefix + re.escape(parts[0])
    for left, right in zip(spans, spans[1:]):
        gap = spelling[left.end():right.start()]
        pattern += (r"['’]" if gap in ("'", "’") else r"(?:[^\S\r\n]|-)+") + re.escape(right[0])
    pattern += suffix
    return len(re.findall(pattern, normalized_text, re.IGNORECASE))


def alternative_phrase_count(text: str, phrases: Iterable[str]) -> int:
    """Count alternative forms without double-counting overlapping tokens."""
    seen_needles: set[tuple[str, ...]] = set()
    for phrase in phrases:
        needle = tuple(tokens(phrase))
        if needle:
            seen_needles.add(needle)
    total = 0
    for segment in text.splitlines() or [text]:
        haystack = tokens(segment)
        spans: set[tuple[int, int]] = set()
        for needle in seen_needles:
            if len(needle) > len(haystack):
                continue
            width = len(needle)
            spans.update(
                (index, index + width)
                for index in range(len(haystack) - width + 1)
                if tuple(haystack[index:index + width]) == needle
            )
        previous_end = 0
        for start, end in sorted(spans, key=lambda span: (span[1], span[0])):
            if start >= previous_end:
                total += 1
                previous_end = end
    return total


def format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def suggestion(counts: list[int], keyword: str = "") -> str:
    total_listings = len(counts)
    positive = [count for count in counts if count > 0]
    coverage = len(positive)

    if not positive:
        return "0"
    if total_listings <= 1:
        return "0-1"
    if total_listings == 2:
        return "1-2" if coverage == 2 else "0-1"

    broadly_supported = coverage >= 2 and coverage / total_listings >= 0.60
    if not broadly_supported:
        return "1" if coverage >= 2 else "0-1"

    cap = 6 if len(tokens(keyword)) == 1 else 3
    baseline = min(cap, max(1, round_half_up(statistics.median(positive))))
    upper = min(cap, max(baseline, round_half_up(statistics.mean(positive))))
    return str(baseline) if baseline == upper else f"{baseline}-{upper}"


def unique_in_order(values: Iterable[str]) -> list[str]:
    seen: set[tuple[str, ...]] = set()
    result: list[str] = []
    for value in values:
        key = tuple(tokens(value))
        if key and key not in seen:
            seen.add(key)
            result.append(value.strip())
    return result


def run_coverage(target: str, competitors: list[str], limit: int) -> None:
    target_set = discovery_phrases(target)
    competitor_sets = [discovery_phrases(text) for text in competitors]
    universe = set(target_set)
    for competitor_set in competitor_sets:
        universe.update(competitor_set)

    rows = []
    for phrase in universe:
        coverage = sum(phrase in block for block in competitor_sets)
        in_target = phrase in target_set
        if coverage < 2 and not in_target:
            continue
        rows.append((phrase, in_target, coverage))

    rows.sort(key=lambda row: (-row[2], not row[1], row[0]))
    print(f"MODE=coverage\tCOMPETITORS={len(competitors)}")
    for phrase, in_target, coverage in rows[:limit]:
        print(
            f"{phrase}\tTARGET={'yes' if in_target else 'no'}"
            f"\tCOVERAGE={coverage}/{len(competitors)}"
        )


def eligible_profiles(profiles, bullets):
    """Keep source positions stable. Adjacent examples are discovery-only."""
    if not isinstance(profiles, list) or len(profiles) != len(bullets):
        raise ValueError("competitor_profiles must align with competitor_bullets")
    indexes = []
    seen = {}
    seen_asins = {}
    for index, profile in enumerate(profiles):
        if not isinstance(profile, dict) or profile.get("tier") not in ("A", "B", "C"):
            raise ValueError("each competitor profile requires tier A, B or C")
        if not all(isinstance(profile.get(key, ""), str) for key in ("title", "highlights", "brand")):
            raise ValueError("competitor title, highlights and brand must be strings")
        if profile["tier"] != "C":
            asin = profile.get("asin", "")
            if not isinstance(asin, str) or (asin.strip() and not re.fullmatch(r"[A-Za-z0-9]{10}", asin.strip())):
                raise ValueError(f"competitor {index + 1} requires a 10-character child ASIN or an empty string")
            asin = asin.strip().upper()
            if asin in seen_asins:
                raise ValueError(f"duplicate competitor ASIN in slots {seen_asins[asin]} and {index + 1}; deduplicate and realign slots")
            if asin:
                seen_asins[asin] = index + 1
            signature = tuple(tokens(" ".join([profile.get("title", ""), profile.get("highlights", ""),
                                                flatten_competitor(bullets[index])])))
            if signature and signature in seen:
                raise ValueError(f"duplicate competitor records {seen[signature]} and {index + 1}; deduplicate and realign slots")
            seen[signature] = index + 1
            indexes.append(index)
    return indexes


METRICS = {
    "purchases": ("购买量", "月购买量", "monthly purchases", "purchases"),
    "weekly_impressions": ("预估周曝光量", "estimated weekly impressions"),
    "volume": ("月搜索量", "月搜索次数", "monthly search volume", "search volume", "suchvolumen"),
    "purchase_rate": ("购买率", "月购买率", "purchase rate", "kaufrate"),
    "conversion": ("转化率", "conversion rate", "cvr", "conversion-rate"),
    "share": ("流量占比", "流量贡献", "流量贡献占比", "traffic share", "traffic contribution"),
    "organic_rank": ("自然排名", "自然搜索排名", "organic rank", "organic ranking", "organischer rang"),
    "clicks": ("点击量", "点击次数", "广告点击量", "clicks", "klicks"),
    "orders": ("订单量", "订单数", "本广告产品订单量", "orders", "bestellungen"),
}
RATES = {"conversion", "purchase_rate", "share"}


def metric_value(field, value):
    """Rates are fractions. Do not guess unsupported units or parse rank ranges."""
    text = unicodedata.normalize("NFKC", str(value)).strip()
    if field in RATES:
        if not re.fullmatch(r"(?:\d+(?:[.,]\d+)?|[.,]\d+)\s*%?", text):
            return None
        number = float(text.rstrip("%").replace(",", "."))
        if text.endswith("%") or number > 1:
            number /= 100
        return round(number, 12) if 0 <= number <= 1 else None
    if isinstance(value, str) and re.fullmatch(r"\d{1,3}([., ])\d{3}(?:\1\d{3})*", text):
        text = re.sub("[., ]", "", text)
    if re.fullmatch(r"\d+(?:[.,]0+)?", text):
        number = int(re.split("[.,]", text)[0])
        if number or field != "organic_rank":
            return number
    return None


def metric_columns(labels, overrides):
    result = {}
    if not isinstance(overrides, dict) or set(overrides) - METRICS.keys():
        raise ValueError("unknown metric_columns mapping")
    for field, names in METRICS.items():
        hits = [k for k in labels if k.casefold() in names]
        if field in overrides:
            hits = [overrides[field]]
        if len(hits) > 1 or hits and (hits[0] not in labels or hits[0] in result):
            raise ValueError(f"check column mapping for {field}")
        if hits:
            result[hits[0]] = field
    return result


def export_rows(source):
    """Read one table. The caller identifies the report, period and listing."""
    if "terms" in source:
        terms = source["terms"]
        if not isinstance(terms, list) or not all(isinstance(t, str) for t in terms):
            raise ValueError("terms must be a list of phrases")
        yield from ((term, {}) for term in terms)
        return
    path = Path(source["path"])
    suffix = path.suffix.lower()
    if suffix == ".csv":
        import csv
        table = path.open(encoding=source.get("encoding", "utf-8-sig"), newline="")
    elif suffix == ".xlsx":
        from openpyxl import load_workbook
        table = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    else:
        raise ValueError("use CSV or XLSX")
    try:
        from itertools import chain, islice
        headers = {source["column"]} if "column" in source else {
            "流量词", "关键词", "搜索词", "买家搜索词", "用户搜索词", "keyword", "keywords", "search term", "suchbegriff"}
        sheets = [None] if suffix == ".csv" else (
            [table[source["sheet"]]] if "sheet" in source else table.worksheets)
        found = []
        for sheet in sheets:
            if sheet is None:
                rows = csv.reader(table, delimiter=source.get("delimiter", ","))
            else:
                sheet.reset_dimensions()
                rows = sheet.values
            preview = list(islice(rows, 50))
            candidates = []
            for n, row in enumerate(preview):
                labels = [str(cell or "").strip() for cell in row]
                hits = [i for i, label in enumerate(labels)
                        if (label if "column" in source else label.casefold()) in headers]
                if hits:
                    candidates.append((sum(map(bool, labels)), -n, labels, hits))
            if candidates:
                found.append((sheet, rows, preview, max(candidates)))
        if not found:
            raise ValueError("no keyword header found, inspect table and specify column")
        if len(found) > 1:
            raise ValueError("select the keyword sheet explicitly")
        sheet, rows, preview, (width, offset, labels, hits) = found[0]
        if source.get("kind") == "competitor":
            ids = {pair for name in [path.stem, sheet.title if sheet else ""]
                   for pair in re.findall(r"(?:^|[-_])(US|DE)[-_](B[A-Z0-9]{9})(?![A-Z0-9])", name.upper())
                   if any(c.isdigit() for c in pair[1])}
            if any(m != source["marketplace"] for m, _ in ids) or len(ids) > 1:
                raise ValueError("conflicting marketplace or ASIN in filename and sheet")
            if ids and not source.get("listing"):
                source["listing"] = ids.pop()[1]
        # SellerSprite exports separate organic and sponsored timestamps.
        keys = labels
        if labels.count("更新时间") == 2 and {"流量词", "自然排名", "广告排名"} <= set(labels):
            keys = [f"{k}_{i}" if k == "更新时间" else k for i, k in enumerate(labels, 1)]
        if len(hits) != 1 or len(set(filter(None, keys))) != width:
            raise ValueError("ambiguous headers, normalize the source columns first")
        index = hits[0]
        unnamed = [i for i, label in enumerate(labels) if not label]
        header = {label.casefold() for label in labels if label}
        keyword_label = labels[index].casefold()
        for number, row in enumerate(chain(preview[1-offset:], rows), 2-offset):
            if ((len(row) > len(labels) and any(v not in (None, "") for v in row[len(labels):]))
                    or (unnamed and any(i < len(row) and row[i] not in (None, "") for i in unnamed))):
                raise ValueError(f"row {number}: data outside named columns")
            value = str(row[index]).strip().casefold() if index < len(row) else ""
            if value != keyword_label and value in header and any(
                    isinstance(v, str) and v.strip().casefold() == keyword_label for v in row):
                raise ValueError(f"row {number}: repeated header moved keyword column")
            if index >= len(row) or row[index] in (None, ""):
                continue
            if value == keyword_label:
                # A real query can itself be "keyword". Numeric observations
                # distinguish that case from another header in a joined export.
                if not any(re.fullmatch(r"[\d., ]+%?", str(v).strip()) for j, v in enumerate(row) if j != index):
                    if any(label and (i >= len(row) or str(row[i]).strip().casefold() != label.casefold())
                           for i, label in enumerate(labels)):
                        raise ValueError(f"row {number}: repeated header changed columns")
                    continue
            yield str(row[index]), {k: v for k, v in zip(keys, row)
                                    if k and k != labels[index] and v not in (None, "")}
    finally:
        table.close()


def rank_pool(queries, limit, min_clicks, sum_sources=()):
    """Rank independent signals within comparable sources. Never score product relevance."""
    windows = {}
    picks = {}
    for q in queries:
        term, market = q["term"], q["marketplace"]
        selected = picks.setdefault(market, {})
        # Aggregate only verified disjoint target rows within one export. Keep
        # original observations and unrelated metrics intact for the audit.
        totals = {}
        for obs in q["observations"] if sum_sources else ():
            if obs.get("source") in sum_sources:
                pair = totals.setdefault(obs["source"], [0, 0])
                pair[0] += obs["signals"]["clicks"]
                pair[1] += obs["signals"]["orders"]
        for obs in q["observations"]:
            kind, period, listing = obs["kind"], obs["period"], obs["listing"]
            if kind in ("focus", "manual"):
                selected.setdefault(term, set()).add(kind)
                continue
            # An undated export is comparable only within its own table.
            source = obs.get("source") if period is None else None
            scope = (market, kind, period, source)
            window = windows.setdefault(scope, dict(marketplace=market, kind=kind, period=period, source=source,
                listings=set(), coverage={}, rankings={}, low_coverage=[]))
            seen = window["coverage"].setdefault(term, set())
            if listing:
                seen.add(listing)
                window["listings"].add(listing)
            scores = obs["signals"]
            if obs.get("source") in sum_sources:
                scores = {k: v for k, v in scores.items() if k not in ("clicks", "orders", "conversion")}
                pair = totals.pop(obs["source"], None)
                if pair:
                    clicks, orders = pair
                    scores.update(clicks=clicks, orders=orders)
                    if clicks:
                        scores["conversion"] = orders / clicks
            for field, value in scores.items():
                row = dict(term=term, value=value, listing=listing)
                if field in ("conversion", "purchase_rate", "orders"):
                    clicks = scores.get("clicks") if field != "purchase_rate" else None
                    row["sample"] = ("unknown" if clicks is None else
                                     "small" if clicks < min_clicks else "sufficient")
                window["rankings"].setdefault(field, []).append(row)
    for window in windows.values():
        selected = picks[window["marketplace"]]
        total = len(window.pop("listings"))
        window["listing_count"] = total
        coverage = {k: len(v) for k, v in window["coverage"].items() if v}
        window["coverage"] = coverage
        for field, rows in window["rankings"].items():
            direction = 1 if field == "organic_rank" else -1
            rows.sort(key=lambda r: (r.get("sample") == "small", direction * r["value"]))
            top, rare = set(), set()
            # Give each query one vote regardless of how many listings exported it.
            rates = {}
            if field in ("purchase_rate", "conversion") and total >= 2:
                for row in rows:
                    if row["listing"] and row["sample"] != "small":
                        rates.setdefault(row["term"], []).append(row["value"])
            median = statistics.median(map(statistics.median, rates.values())) if rates else 0
            for row in rows:
                name = row["term"]
                if row.get("sample") == "small" or not row["value"]:
                    continue
                if len(top) < limit:
                    top.add(name)
                    selected.setdefault(name, set()).add(field)
                if (rates and row["listing"] and coverage[name] * 2 <= total and row["value"] > median
                        and name not in rare and len(rare) < limit):
                    rare.add(name)
                    window["low_coverage"].append(dict(row, metric=field))
                    selected.setdefault(name, set()).add("low_coverage")
    return list(windows.values()), {m: {k: sorted(v) for k, v in terms.items()} for m, terms in picks.items()}


def pasted_groups(text):
    """One line per query, optional standalone ASIN heading per block."""
    asin, terms = None, []
    for line in text.splitlines() + [""]:
        line = line.strip().rstrip("\\").strip()
        header = re.fullmatch(r"(?:ASIN\s*[:：]?\s*)?(B[A-Z0-9]{9})", line, re.I)
        if line and (not header or not any(c.isdigit() for c in header[1])):
            terms.append(line)
            continue
        if terms:
            yield asin, terms
            asin, terms = None, []
        if header:
            asin = header[1].upper()


def keyword_pool(sources, limit=20, min_clicks=20):
    """Keep original observations. Failed tables never contribute partial rows."""
    if not isinstance(sources, list) or not sources:
        raise ValueError("pool requires sources")
    if any(type(x) is not int or x < 1 for x in (limit, min_clicks)):
        raise ValueError("limit and min_clicks must be positive integers")
    groups, errors, warnings = {}, [], []
    raw = 0
    sum_sources = set()
    positions = {}
    for i, source in enumerate(sources, 1):
        try:
            if not isinstance(source, dict) or sum(k in source for k in ("terms", "text", "path")) != 1:
                raise ValueError("supply terms or a file path")
            source = source.copy()
            if "text" in source:
                source["terms"] = source.pop("text")
            kind = source.get("kind", "pool")
            market, period = source["marketplace"], source.get("period")
            listing = source.get("listing") if kind == "competitor" else None
            if market not in ("US", "DE") or kind not in ("manual", "focus", "pool", "competitor", "target"):
                raise ValueError("check marketplace and source kind")
            if any(x is not None and (not isinstance(x, str) or not x.strip()) for x in (period, listing)):
                raise ValueError("check period and listing labels")
            try:
                pasted = source.get("terms")
                ranks = []
                if isinstance(pasted, str):
                    blocks = list(pasted_groups(pasted))
                    rows = [(p, {}) for _, block in blocks for p in block]
                    if kind == "competitor":
                        if listing and len(blocks) > 1:
                            raise ValueError("use one listing per pasted group")
                        ranks = [(listing or asin, n, rank, len(block))
                                 for n, (asin, block) in enumerate(blocks, 1)
                                 for rank in range(1, len(block) + 1)]
                else:
                    rows = [(p, m) for p, m in export_rows(source) if p.strip()]
                    if kind == "competitor":
                        listing = source.get("listing")
            except Exception as exc:
                # Workbook readers may raise backend-specific ZIP and XML errors.
                raise ValueError(f"cannot read table ({type(exc).__name__}): {exc}") from exc
            if not rows:
                raise ValueError("no usable queries")
            labels = {k for _, m in rows for k in m}
            columns = metric_columns(labels, source.get("metric_columns", {}))
            combine = source.get("sum_target_rows", False)
            if type(combine) is not bool or (combine and kind != "target"):
                raise ValueError("sum_target_rows requires a boolean and a target export")
            if combine:
                counts = {v: k for k, v in columns.items() if v in ("clicks", "orders")}
                if len(counts) != 2 or any(metric_value(f, row.get(k)) is None
                                           for _, row in rows for f, k in counts.items()):
                    raise ValueError("sum_target_rows requires complete clicks and orders")
                sum_sources.add(i)
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(dict(source=i, error=str(exc)))
            continue
        if "path" in source and not columns:
            warnings.append(dict(source=i, issue="no recognized metric data, check headers and mapping"))
        invalid = set()
        for j, (phrase, metrics) in enumerate(rows):
            if ranks:
                listing, block, rank, size = ranks[j]
            if listing and re.fullmatch("B[A-Z0-9]{9}", listing, re.I):
                listing = listing.upper()
            phrase = " ".join(unicodedata.normalize("NFC", phrase).split())
            raw += 1
            key = market, phrase.lower().replace("’", "'")
            group = groups.setdefault(key, dict(marketplace=market, term=phrase, listings=[], observations=[]))
            if listing and listing not in group["listings"]:
                group["listings"].append(listing)
            scores = {}
            for label, field in columns.items():
                if label in metrics:
                    value = metric_value(field, metrics[label])
                    if value is None:
                        invalid.add(label)
                    else:
                        scores[field] = value
            if kind == "target" and scores.get("clicks") and "orders" in scores:
                scores["conversion"] = scores["orders"] / scores["clicks"]
            observation = dict(kind=kind, listing=listing, period=period, metrics=metrics, signals=scores)
            if not listing or period is None:
                observation["source"] = i
            if ranks:
                observation.update(group=block, position=rank, group_size=size, source=i)
                # Only compare positions within the same paste or a known period.
                batch = (market, period, i if period is None else None)
                by_group = positions.setdefault(batch, {}).setdefault(group["term"], {})
                identity = listing or (i, block)
                by_group[identity] = min(by_group.get(identity, (math.inf,)), (rank, (rank - 1) / size))
            # Compare normalized numeric columns but retain unrecognized evidence.
            other = {k: v for k, v in metrics.items() if columns.get(k) not in scores}
            signature = (kind, observation.get("source", listing), period, observation.get("group"),
                         tuple(sorted(scores.items())), tuple(sorted(other.items())))
            if signature not in group.setdefault("_seen", set()):
                group["_seen"].add(signature)
                group["observations"].append(observation)
        if invalid:
            warnings.append(dict(source=i, issue="unparsed values omitted from ranking", columns=sorted(invalid)))
    if not groups:
        raise ValueError(f"no usable sources: {errors}")
    queries = list(groups.values())
    for q in queries:
        del q["_seen"]
    windows, shortlist = rank_pool(queries, limit, min_clicks, sum_sources)
    ordered = []
    for (market, period, source_id), batch in positions.items():
        rows = [dict(term=term, groups=len(hits), best=min(hits.values())[0],
                     mean_relative=round(statistics.mean(v for _, v in hits.values()), 4),
                     top10=sum(n <= 10 for n, _ in hits.values())) for term, hits in batch.items()]
        rows.sort(key=lambda r: (-r["top10"], -r["groups"], r["mean_relative"], r["best"]))
        ordered.append(dict(marketplace=market, period=period, source=source_id, rows=rows))
        for row in rows[:limit]:
            shortlist[market].setdefault(row["term"], []).append("paste_order")
    return dict(raw=raw, unique=len(groups), errors=errors, warnings=warnings, paste_rankings=ordered,
                windows=windows, shortlist=shortlist, queries=queries)


def brand_leads(profiles, target_words=()):
    """Find unreviewed openings before shared product wording, not proof of a brand."""
    titles = [tokens(p.get("title", "")) for p in profiles]
    for i, (profile, words) in enumerate(zip(profiles, titles), 1):
        if "brand" in profile or len(words) < 2 or not is_content_token(words[0]):
            continue
        others = {w for row in titles if row and row[0] != words[0] for w in row}
        lead = []
        for word in words[:4]:
            if word in others or word in target_words or not word.isalpha() or word in STOP:
                break
            lead.append(word)
        if lead:
            yield i, " ".join(lead)


def brand_pattern(brands):
    """Match whole Latin names, including spaced, hyphenated and joined forms."""
    names = []
    for brand in brands:
        parts = tokens(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", brand))
        if parts and not re.search(r"[\u3400-\u9fff]", brand):
            names.append(r"[ \t'’&./‐‑–-]*".join(map(re.escape, parts)))
    if names:
        return re.compile(rf"(?<![{TOKEN_CLASS}])(?:{'|'.join(sorted(names, key=len, reverse=True))})(?![{TOKEN_CLASS}])", re.I)


def same_form(term, alternative, market):
    """Conservative comparison for suggested forms, never seller-approved aliases."""
    def parts(value):
        return tokens(value.replace("’", "").replace("'", ""))

    def stems(word):
        if word in ("ounce", "ounces", "oz"):
            return {"oz"}
        if market == "DE":
            return {word, re.sub(r"(?<=\w{4})(?:e|en|er|em|es|n)$", "", word)}
        return {word, re.sub(r"ies$", "y", word), re.sub(r"s$", "", word),
                re.sub(r"(?<=[sxz])es$|(?<=[cs]h)es$", "", word)}

    a, b = parts(term), parts(alternative)
    return "".join(a) == "".join(b) or (len(a) == len(b) and
            all(stems(x) & stems(y) for x, y in zip(a, b)))


def screen_forms(specs, market):
    """Separate nonliteral suggestions before benchmarking or awarding coverage."""
    excluded = []
    for spec in specs:
        keep = []
        for v in spec["variants"]:
            (keep if same_form(spec["term"], v, market) else excluded).append(v)
        spec["variants"] = keep
    return excluded


def branded_keyword(spec, pattern):
    return pattern and any(pattern.search(v) for v in [spec["term"], *spec["variants"]])


def source_excerpt(field, searchable, forms):
    """Reuse the matched line without crossing Bullet or brand boundaries."""
    for form in forms:
        pos = searchable.find(form)
        if pos < 0:
            continue
        line = searchable.count("\n", 0, pos)
        index = searchable.count(" ", searchable.rfind("\n", 0, pos) + 1, pos)
        text = unicodedata.normalize("NFC", field.splitlines()[line])
        # A joined measurement contributes two tokens at the same source span.
        words = [m for m in TOKEN_RE.finditer(text) for _ in JOINED_UNIT_RE.split(m[0])]
        first = words[max(0, index - 3)]
        last = words[min(len(words), index + len(form.split()) + 3) - 1]
        return text[first.start():last.end()]
    return ""


def discover(profiles, bullets, specs, limit=50, brand_re=None, *, sources=None):
    """Field coverage for editorial review. No discovery hit is a placement rule."""
    eligible = eligible_profiles(profiles, bullets)
    fields = ("title", "highlights", "bullets")
    records = [(p.get("title", ""), p.get("highlights", ""), flatten_competitor(b))
               for p, b in zip(profiles, bullets)]
    available = {key: sum(bool(records[i][pos].strip()) for i in eligible)
                 for pos, key in enumerate(fields)}
    if brand_re:
        records = [tuple(brand_re.sub("\n", field) for field in row) for row in records]
    # Share tokenization across candidates. Spaces bound tokens and newlines separate Bullets.
    lines = [[[tokens(line) for line in field.splitlines()] for field in row] for row in records]
    phrases = {}
    for i in eligible if limit else []:
        for field in lines[i]:
            for terms in field:
                for width in range(1, 6):
                    for j in range(len(terms) - width + 1):
                        span = terms[j:j + width]
                        if is_content_token(span[0]) and is_content_token(span[-1]):
                            phrases.setdefault(" ".join(span), set()).add(i)
    common = sorted((p for p, hits in phrases.items() if len(hits) >= 2),
                    key=lambda p: (-len(phrases[p]), -len(p.split()), p))
    candidates = {spec["term"]: spec.get("variants", []) for spec in specs}
    requested = set(candidates)
    for phrase in common[:limit]:
        candidates.setdefault(phrase, [])
    searchable = [["\n".join(" " + " ".join(line) + " " for line in field) for field in row]
                  for row in lines]
    rows = []
    for phrase, variants in candidates.items():
        forms = [" " + " ".join(parts) + " " for parts in map(tokens, [phrase, *variants]) if parts]
        hits = {key: {i for i, row in enumerate(searchable)
                      if any(form in row[pos] for form in forms)}
                for pos, key in enumerate(fields)}
        matched = set().union(*hits.values())
        exact = sum(any(exact_count(field, phrase) for field in records[i]) for i in matched.intersection(eligible))
        if sources is not None and phrase in requested and matched.intersection(eligible):
            slots = sorted(matched.intersection(eligible))
            i = min(slots, key=lambda n: profiles[n]["tier"])
            col = next(j for j, key in enumerate(fields) if i in hits[key])
            excerpt = source_excerpt(records[i][col], searchable[i][col], forms)
            sources[phrase] = dict(slots=[n + 1 for n in slots], example_slot=i + 1,
                                   field=fields[col], excerpt=excerpt)
        rows.append({"keyword": phrase, "coverage": len(matched.intersection(eligible)), "exact_coverage": exact,
                     "eligible": len(eligible), "available_by_field": available,
                     "by_tier": {tier: sum(profiles[i]["tier"] == tier for i in matched)
                                 for tier in "ABC"},
                     "by_field": {k: len(v.intersection(eligible)) for k, v in hits.items()}})
    return rows


def recurring_title_phrases(profiles, selected, brand_re=None, limit=12):
    """Surface long title spans separately from high-frequency Bullet vocabulary."""
    hits = {}
    examples = {}
    normalized = set()
    for i in selected:
        title = profiles[i].get("title", "")
        if brand_re:
            title = brand_re.sub("\n", title)
        # Keep decimal punctuation, apostrophes and hyphens in the source example.
        for part in re.split(r"(?<!\d)[.,]|[.,](?!\d)|[\n|/;:()\[\]&+–—]", title):
            # Split joined inches before forming spans, without changing literal checks.
            original = part
            part = re.sub(r"\b(\d+(?:[.,]\d+)?)(inch(?:es)?)\b", r"\1 \2", part, flags=re.I)
            words = list(TOKEN_RE.finditer(part))
            for start, first in enumerate(words):
                if not is_content_token(first[0].lower()):
                    continue
                for last in words[start + 2:start + 8]:
                    if not is_content_token(last[0].lower()):
                        continue
                    span = part[first.start():last.end()]
                    key = tuple(tokens(span))
                    hits.setdefault(key, set()).add(i + 1)
                    if key not in examples or (key in normalized and span in original):
                        examples[key] = span
                        if span in original:
                            normalized.discard(key)
                        else:
                            normalized.add(key)
    # Drop nested spans only if the longer one covers the same source slots.
    ranked = sorted((k for k in hits if len(hits[k]) >= 2),
                    key=lambda k: (-len(hits[k]), -len(k)))
    kept = []
    for key in ranked:
        if any(hits[key] == hits[other] and key == other[j:j + len(key)]
               for other in kept for j in range(len(other) - len(key) + 1)):
            continue
        kept.append(key)
        if len(kept) >= limit:
            break
    return [{"phrase": examples[k], "slots": sorted(hits[k])} for k in kept]


def sparse_terms(rows, shortlist, observed):
    """Surface thin evidence for editorial review without changing placements."""
    if not observed:
        return []
    requested = {spec["term"] for spec in shortlist}
    return [r["keyword"] for r in rows if r["keyword"] in requested
            and (r["coverage"] <= 1 or 5 * r["coverage"] <= observed)]


def compact_discovery(rows):
    """Factor out shared denominators without dropping candidates or changing their order."""
    if not rows:
        return []
    return {
        "eligible": rows[0]["eligible"],
        "available_by_field": rows[0]["available_by_field"],
        "columns": ["keyword", "coverage", "tier_A", "tier_B", "tier_C", "title", "highlights", "bullets", "exact_coverage"],
        "rows": [[r["keyword"], r["coverage"], *(r["by_tier"][t] for t in "ABC"),
                  *(r["by_field"][f] for f in ("title", "highlights", "bullets")), r["exact_coverage"]] for r in rows],
    }


def bullet_metrics(keywords: list[str], competitors: list[str], variants=None, brand_re=None) -> list[dict[str, object]]:
    competitors = [text for text in competitors if text.strip()]
    if brand_re:
        competitors = [brand_re.sub("\n", text) for text in competitors]
    rows: list[dict[str, object]] = []
    for keyword in unique_in_order(keywords):
        forms = [keyword, *(variants or {}).get(keyword, [])]
        counts = [alternative_phrase_count(text, forms) if len(forms) > 1
                  else phrase_count(text, keyword) for text in competitors]
        positive = [count for count in counts if count > 0]
        rows.append({
            "keyword": keyword,
            "exact_counts": [exact_count(t, keyword) for t in competitors],
            "coverage": len(positive),
            "competitors": len(competitors),
            "counts": counts,
            "median_nonzero": statistics.median(positive) if positive else 0,
            "mean_nonzero": statistics.mean(positive) if positive else 0,
            "suggested": suggestion(counts, keyword),
        })
    return rows


def run_bullet(keywords: list[str], competitors: list[str], json_output: bool = False) -> None:
    rows = bullet_metrics(keywords, competitors)
    if json_output:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    print(f"MODE=bullet\tCOMPETITORS={sum(bool(text.strip()) for text in competitors)}")
    print("KEYWORD\tCOVERAGE\tCOUNTS\tMEDIAN_NONZERO\tMEAN_NONZERO\tSUGGESTED")

    for row in rows:
        print(
            f"{row['keyword']}\t{row['coverage']}/{row['competitors']}"
            f"\t{','.join(str(count) for count in row['counts'])}"
            f"\t{format_number(float(row['median_nonzero']))}"
            f"\t{format_number(float(row['mean_nonzero']))}"
            f"\t{row['suggested']}"
        )


def parse_cli() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--file",
        help="read UTF-8 JSON (with or without BOM) from a file instead of stdin",
    )
    subparsers = parser.add_subparsers(dest="mode")

    coverage = subparsers.add_parser("coverage")
    coverage.add_argument("--target", default="")
    coverage.add_argument("--competitor", action="append", default=[])
    coverage.add_argument("--limit", type=int, default=200)

    bullet = subparsers.add_parser("bullet")
    bullet.add_argument("--keyword", action="append", default=[])
    bullet.add_argument("--competitor", action="append", default=[])
    bullet.add_argument("--json", action="store_true", help="emit machine-readable JSON")

    return parser.parse_args()


def read_json_input(path: str | None) -> dict[str, object]:
    if path:
        raw = Path(path).read_text(encoding="utf-8-sig")
    else:
        raw = sys.stdin.read()
        if raw.startswith("\ufeff"):
            raw = raw[1:]
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("top-level JSON must be an object")
    return data


def _configure_utf8_streams() -> None:
    for stream, errors in ((sys.stdin, "strict"), (sys.stdout, "replace"), (sys.stderr, "replace")):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors=errors)
            except (AttributeError, ValueError, OSError):
                pass


def main() -> None:
    _configure_utf8_streams()
    file_path: str | None = None
    if len(sys.argv) > 1:
        args = parse_cli()
        if args.mode == "coverage":
            run_coverage(args.target, args.competitor, max(1, args.limit))
            return
        if args.mode == "bullet":
            run_bullet(args.keyword, args.competitor, args.json)
            return
        if args.file:
            file_path = args.file
        else:
            raise SystemExit("Choose coverage or bullet mode.")

    data = read_json_input(file_path)
    if not isinstance(data, dict):
        raise SystemExit("Expected an object")
    if data.get("mode") == "pool":
        try:
            print(json.dumps(keyword_pool(data.get("sources"), data.get("limit", 20), data.get("min_clicks", 20)), ensure_ascii=False, default=str))
        except (ImportError, OSError, KeyError, ValueError) as error:
            raise SystemExit(str(error)) from error
        return
    if data.get("mode") == "plan":
        # Reuse the production schema so the two passes count exactly the same forms.
        from run_listing_pipeline import normalize_competitor_bullets, normalize_keyword_specs
        try:
            bullets = normalize_competitor_bullets(data.get("competitor_bullets"), "competitor_bullets")
            profiles = data.get("competitor_profiles", [])
            specs = normalize_keyword_specs(data.get("keyword_candidates", []), "keyword_candidates")
            selected = eligible_profiles(profiles, bullets)
            pattern = brand_pattern(p.get("brand", "") for p in profiles)
            specs = [s for s in specs if not branded_keyword(s, pattern)]
            excluded = screen_forms(specs, data.get("marketplace", "US"))
            review = normalize_keyword_specs(data.get("review_terms"), "review_terms")
            review = [s for s in review if not branded_keyword(s, pattern)]
            excluded.extend(screen_forms(review, data.get("marketplace", "US")))
            shortlist = normalize_keyword_specs(specs + review, "discovery")
            sources = {}
            rows = discover(profiles, bullets, shortlist, brand_re=pattern, sources=sources)
            observed = sum(any(s.strip() for s in (profiles[i].get("title", ""),
                               profiles[i].get("highlights", ""), *bullets[i])) for i in selected)
            compact = data.get("compact") is True
            if compact and sources:
                columns = ["slots", "example_slot", "field", "excerpt"]
                sources = {"columns": columns, "rows": {term: [s[c] for c in columns]
                                                       for term, s in sources.items()}}
            print(json.dumps({
                "sources": sources,
                "sparse_terms": sparse_terms(rows, shortlist, observed),
                "brand_review": dict(brand_leads(profiles)),
                "excluded_forms": excluded,
                "title_phrases": recurring_title_phrases(profiles, selected, pattern),
                "discovery": compact_discovery(rows) if compact else rows,
                "benchmark": bullet_metrics([s["term"] for s in specs],
                    [flatten_competitor(bullets[i]) for i in selected],
                    {s["term"]: s["variants"] for s in specs}, pattern)
            }, ensure_ascii=False, separators=(",", ":") if compact else None))
        except ValueError as error:
            raise SystemExit(str(error)) from error
        return
    for key in ("keywords", "competitors"):
        entries = data.get(key, [])
        if not isinstance(entries, list) or not all(
            isinstance(x, str) or (key == "competitors" and isinstance(x, list)
                                   and all(isinstance(part, str) for part in x))
            for x in entries
        ):
            raise SystemExit(f"Invalid {key} array")
    mode = data.get("mode", "coverage")
    competitors = [
        flatten_competitor(value)
        for value in (data.get("competitors", []) or [])
    ]

    if mode == "coverage":
        run_coverage(
            str(data.get("target", "") or ""),
            competitors,
            max(1, int(data.get("limit", 200))),
        )
    elif mode == "bullet":
        run_bullet(
            [str(value) for value in (data.get("keywords", []) or [])],
            competitors,
            bool(data.get("json", False)),
        )
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
