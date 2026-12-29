"""Localize added measurement copy only. Keep photo evidence and source plans intact."""

import re
from decimal import ROUND_HALF_UP, localcontext
from decimal import Decimal as D

# Conversion factors use millimetres, grams and millilitres as common bases.
UNITS = {
    "mm": ("length", "1", "millimeters millimeter millimetres millimetre 毫米"),
    "cm": (
        "length",
        "10",
        "centimeters centimeter centimetres centimetre zentimeter 厘米",
    ),
    "m": ("length", "1000", "meters meter metres metre 米"),
    "in": ("length", "25.4", 'inches inch zoll 英寸 吋 ″ "'),
    "ft": ("length", "304.8", "feet foot fuß 英尺 ′ '"),
    "yd": ("length", "914.4", "yards yard 码"),
    "g": ("weight", "1", "grams gram gramm 克"),
    "kg": ("weight", "1000", "kilograms kilogram kilogramm 公斤 千克"),
    "oz": ("weight", "28.349523125", "ounces ounce 盎司"),
    "lb": ("weight", "453.59237", "pounds pound lbs 磅"),
    "mL": ("volume", "1", "milliliters milliliter millilitres millilitre 毫升"),
    "L": ("volume", "1000", "liters liter litres litre 升"),
    "fl oz": ("volume", "29.5735295625", "floz 液量盎司"),
    "gal": ("volume", "3785.411784", "gallons gallon 加仑"),
}
US = {"in", "ft", "yd", "oz", "lb", "fl oz", "gal"}
ALIASES = {
    alias.casefold(): name
    for name, (_, _, aliases) in UNITS.items()
    for alias in [name, *aliases.split()]
}
ALIASES.update(
    {
        "us gal": "gal",
        "us fl oz": "fl oz",
        "fluid ounces": "fl oz",
        "fluid ounce": "fl oz",
        "fl. oz": "fl oz",
    }
)
TOKEN = "|".join(map(re.escape, sorted(ALIASES, key=len, reverse=True)))
NUMBER = r"(?:\d+(?:[ \t]+\d+/\d+|/\d+|[.,]\d+)?|[.,]\d+)"
JOIN = r"([ \t]*(?:[x×X*–—~至-]|to|bis)[ \t]*)"
VALUES = rf"{NUMBER}(?:{JOIN}{NUMBER}){{0,2}}"
MEASURE = re.compile(
    rf"(?<![A-Za-z0-9_./,])(?P<values>{VALUES})[ \t\u00a0]*(?P<unit>{TOKEN})(?![a-zA-Z0-9²³^]|/[a-zA-Z])",
    re.IGNORECASE,
)


def market_code(config):
    override = config.get("display_units", "auto")
    if override != "auto":
        if override not in ("us", "metric", "original"):
            raise ValueError("unsupported display_units")
        return {"us": "US", "metric": "DE", "original": ""}[override]
    market = str(config.get("market") or "Amazon US").strip().casefold()
    if market in {
        "us",
        "usa",
        "amazon us",
        "amazon.com",
        "www.amazon.com",
        "美国站",
        "美国",
        "us marketplace",
        "united states",
        "amazon usa",
        "en-us",
    }:
        return "US"
    if market in {
        "de",
        "amazon de",
        "amazon.de",
        "www.amazon.de",
        "德国站",
        "德国",
        "deutschland",
        "germany",
        "amazon germany",
        "de-de",
    }:
        return "DE"
    return ""


def destination(code, source, largest):
    if (source in US) == (code == "US"):
        return source
    if code == "US":
        return {
            "length": "ft" if largest >= 1000 else "in",
            "weight": "lb" if largest >= D("453.59237") else "oz",
            "volume": "gal" if largest >= D("3785.411784") else "fl oz",
        }[UNITS[source][0]]
    return {
        "length": "m" if largest >= 1000 else ("cm" if largest >= 10 else "mm"),
        "weight": "kg" if largest >= 1000 else "g",
        "volume": "L" if largest >= 1000 else "mL",
    }[UNITS[source][0]]


def display(value, code, converted):
    if converted:
        # Keep two decimals normally and enough digits for small nonzero values.
        places = max(2, 1 - value.adjusted()) if value else 2
        value = value.quantize(D(1).scaleb(-places), rounding=ROUND_HALF_UP)
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",") if code == "DE" else text


def quantity(value):
    if "/" in value:
        parts = value.split()
        numerator, denominator = parts[-1].split("/")
        if not int(denominator):
            raise ValueError("invalid measurement fraction")
        return D(parts[0] if len(parts) == 2 else 0) + D(numerator) / D(denominator)
    if re.fullmatch(r"[1-9]\d{0,2}[,.]\d{3}", value):
        raise ValueError(
            "ambiguous decimal or thousands separator: normalize from source"
        )
    return D(value.replace(",", "."))


# Match paired equivalents before converting individual quantities. Retain the
# expression in the target system only when both agree to displayed precision.
PAIR = re.compile(
    rf"(?<![A-Za-z0-9_./,])(?P<a>{VALUES})\s*(?P<ua>{TOKEN})\s*"
    rf"(?:\(\s*(?P<b>{VALUES})\s*(?P<ub>{TOKEN})\s*\)"
    rf"|[/|]\s*(?P<c>{VALUES})\s*(?P<uc>{TOKEN})(?![A-Za-z0-9]))",
    re.IGNORECASE,
)


def paired(match, code):
    a, b = match["a"], match["b"] or match["c"]
    u, v = (
        ALIASES[match["ua"].casefold()],
        ALIASES[(match["ub"] or match["uc"]).casefold()],
    )
    if UNITS[u][0] != UNITS[v][0] or (u in US) == (v in US):
        return match[0]
    left, right = (re.split(JOIN, item, flags=re.IGNORECASE)[::2] for item in (a, b))
    f, g = D(UNITS[u][1]), D(UNITS[v][1])
    if len(left) != len(right):
        raise ValueError("check dimensions in paired measurements")
    for i, j in zip(left, right, strict=True):
        x, y = quantity(i), quantity(j)
        tolerance = min(
            max(x * f, y * g) * D("0.005"),
            max(
                f * D(1).scaleb(x.as_tuple().exponent),
                g * D(1).scaleb(y.as_tuple().exponent),
            )
            / 2,
        )
        if abs(x * f - y * g) > tolerance:
            raise ValueError("conflicting paired measurements: use verified source")
    return a + " " + u if (u in US) == (code == "US") else b + " " + v


def localize(text, config):
    """Convert standalone quantities, ranges and shared-unit dimension chains."""
    code = market_code(config)
    if not code or not text:
        return text

    def combined(match):
        inches = quantity(match["feet"]) * 12 + quantity(match["inches"])
        return display(inches * D("2.54"), "DE", True) + " cm"

    if re.search(rf"\d[,.]\d{{3}}[,.]\d+\s*(?:{TOKEN})\b", text, re.IGNORECASE):
        raise ValueError("normalize grouped measurement from source")
    if code == "DE":
        text = re.sub(
            rf"""(?<![\w.,/])(?P<feet>\d+)\s*(?:ft|feet|foot|′|')\s*(?P<inches>{NUMBER})\s*(?:inches|inch|in|″|")(?![A-Za-z0-9])""",
            combined,
            text,
            flags=re.IGNORECASE,
        )

    def replace(match):
        source = ALIASES[match["unit"].casefold()]
        if match["unit"].lower() == "in" and re.match(
            r"\s+(?:1|one|a|the|every|stock|pack|set|box|seconds?|minutes?)\b",
            text[match.end() :],
            re.IGNORECASE,
        ):
            return match[0]
        parts = re.split(JOIN, match["values"], flags=re.IGNORECASE)
        with localcontext() as ctx:
            ctx.prec = 50
            quantities = [quantity(n) for n in parts[::2]]
            # A length per piece or a multipack of mass/volume is a count times
            # a measurement. Never convert the count into a dimension.
            if (
                len(parts) == 3
                and parts[1].strip().lower() in ("x", "×", "*")
                and (
                    UNITS[source][0] != "length"
                    or re.match(
                        r"\s*(?:each|per\b|pro\b|je\b|每)",
                        text[match.end() :],
                        re.IGNORECASE,
                    )
                )
            ):
                return (
                    parts[0]
                    + parts[1]
                    + localize(parts[2] + " " + match["unit"], config)
                )
            base = D(UNITS[source][1])
            target = destination(code, source, max(quantities) * base)
            if (
                target == source
                and ("," if code == "US" else ".") not in match["values"]
                and match["unit"] == target
            ):
                return match[0]
            parts[::2] = [
                display(
                    q * base / D(UNITS[target][1]),
                    code,
                    target != source or "/" in match["values"],
                )
                for q in quantities
            ]
            return "".join(parts) + " " + target

    text = PAIR.sub(lambda m: paired(m, code), text)
    return MEASURE.sub(replace, text)


def labels_for(row, config):
    labels = row.get("approved_labels", [])
    if not isinstance(labels, list) or not all(
        isinstance(x, str) and x.strip() for x in labels
    ):
        raise ValueError("invalid labels")
    return [localize(label, config) for label in labels]
