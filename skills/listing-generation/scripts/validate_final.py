#!/usr/bin/env python3
"""Validate a finalized US/DE Amazon listing from JSON.

Read JSON from stdin or from ``--file PATH``. This script uses only the
Python standard library so it runs on macOS and Windows.

Required keys:
  marketplace: "US" or "DE"
  title: string
  highlights: string
  claim_audit: non-empty output from claim_review.py, including exact source
               and Chinese location matches for every used claim
  field_claim_ids: mapping from every scope-selected field to used claim IDs
  translations: Chinese translations of every scope-selected field

Optional keys:
  scope: "full_listing" (default) or "title_highlights". Full scope requires
         exactly five bullets and description; partial scope must omit them.
  bullets: exactly five strings in full_listing
  description: source-language description string in full_listing
  keywords: [{"phrase": str, "target": int|"N-M", "reported_used": int,
              "source": "competitor"|"user_priority",
              "eligible_locations": [field names],
              "override_reason": str}]
  blocked_terms: [{"term": str, "match": "phrase"|"substring",
                   "reason": str}]
  own_brand: string
  competitor_brands: [strings]
  package_components: [{"component": str, "source_singular": [str],
                       "source_plural": [str], "translation_terms": [str],
                       "present": bool, "count": int|null,
                       "listing_matches": {field: source wording},
                       "translation_matches": {field: Chinese wording}}]
  compatibility_targets: [Brand/Model strings]
  competitors: [competitor Bullet text strings]
  copy_exemptions: [allowed source-language phrases]

Exit status is 1 when any hard check fails, otherwise 0. Working-target and
justified keyword-override notices are WARN results and do not fail the process.
Security-sensitive collection fields must use the documented JSON list types;
wrong collection types are hard schema failures rather than empty defaults.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from collections import Counter
from pathlib import Path

import kwfreq
from policy_rules import (
    CERTIFICATION_TRANSLATION_RULES,
    HIGH_RISK_TRANSLATION_PATTERNS,
    NONRECOVERABLE_PATTERNS,
    NONRECOVERABLE_TRANSLATION_PATTERNS,
    PACKAGE_DISCLOSURE_PATTERNS,
    REGULATED_DELIVERABLE_PATTERNS,
    UNSUPPORTED_MARKETING_PATTERNS,
    strip_negative_risk_disclaimers,
    strip_non_commercial_disclaimer,
    strip_zh_negative_risk_disclaimers,
)

TOKEN_RE = kwfreq.TOKEN_RE
JOINED_UNIT_RE = kwfreq.JOINED_UNIT_RE
INVALID_KEYWORD_OVERRIDE_RE = re.compile(
    r"\b(?:seo|rank(?:ing)?|keyword\s+density|search\s+volume|important\s+keyword|"
    r"competitor\s+frequency|fill(?:ing)?\s+length)\b|"
    r"提高排名|关键词密度|搜索量|重要关键词|竞品频次|凑字(?:数)?",
    re.IGNORECASE,
)
ASIN_RE = re.compile(r"\bB0[A-Z0-9]{8}\b", re.IGNORECASE)
URL_RE = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)
ENCODED_ENTITY_RE = re.compile(r"&(?:#x?[0-9A-Fa-f]+|[A-Za-z]+);")
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?<!\w)\+?\d[\d\s()./-]{6,}\d(?!\w)")
ISO_DATE_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])$")
# Slash-separated size specs and numeric ranges never use phone-style leading
# zeros, and must be followed by an unambiguous unit (not English "in" or "a").
SLASH_DIM_SEGMENT = r"(?:0[.,]\d+|[1-9]\d{0,3}(?:[.,]\d+)?)"
SLASH_DIMENSION_RE = re.compile(rf"^{SLASH_DIM_SEGMENT}(?:\s*/\s*{SLASH_DIM_SEGMENT})+$")
RANGE_DIM_SEGMENT = r"(?:0[.,]\d+|[1-9]\d{0,4}(?:[.,]\d+)?)"
NUMERIC_RANGE_RE = re.compile(
    rf"^(?P<low>{RANGE_DIM_SEGMENT})\s*-\s*(?P<high>{RANGE_DIM_SEGMENT})$"
)
SLASH_UNIT_FOLLOW_RE = re.compile(
    r"^\s*(?:mm|cm|km|kg|mg|ml|cl|oz|lbs?|ft|µm|μm|inch(?:es)?|zoll|"
    r"mah|ma|ah|wh|kwh|hz|khz|mhz|ghz|rpm|pcs|psi|bar|lm|lux|db|g|m|l|w|v|k)\b",
    re.IGNORECASE,
)
NUMERIC_MODEL_RE = re.compile(
    r"\b(?:model\b(?:[ \t]+(?:number\b|no\b\.?))?|"
    r"part[ \t]+(?:number\b|no\b\.?)|modell(?:nummer)?\b|teilenummer\b)"
    r"[ \t]*[:#]?[ \t]*(?P<number>[0-9]+)(?!\w)",
    re.IGNORECASE,
)
MODEL_CONTACT_RE = re.compile(
    r"\b(?:call|phone|telephone|tel|contact|fax|whatsapp|hotline|"
    r"telefon|anrufen|rufnummer|kontakt)\b", re.IGNORECASE,
)
END_PUNCTUATION = tuple(".!?;,:。！？；：")
# Generic source-copy budget; category-specific requirements may be stricter.
DESCRIPTION_LIMIT = 2000
PROHIBITED_TITLE_CHARS = set("!$?_{}^¬¦")
PROHIBITED_BULLET_CHARS = set("™®€…†‡¢£¥©±~°*—")
JOINED_BULLET_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)?(?:mm|cm|ml|kg|oz|lbs?|in|ft|m|l|g)\b",
    re.IGNORECASE,
)
STANDALONE_SINGLE_DIGIT_RE = re.compile(
    r"(?<![A-Za-z0-9/×])(?<!\d[.,:/-])([1-9])(?![A-Za-z0-9/×])(?![.,]\d)"
    r"(?!\s*-?\s*(?:mm|cm|ml|kg|oz|lbs?|in|inch(?:es)?|zoll|ft|m|l|g|w|v|a|mah|°\s*[cf])\b)"
    r"(?!\s*%)",
    re.IGNORECASE,
)
EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "]"
)

DE_TIP_1 = (
    "1. Aufgrund unterschiedlicher Bildschirme und Lichtverhältnisse kann es "
    "zu leichten Farbabweichungen kommen. Bitte beziehen Sie sich auf das "
    "tatsächliche Produkt."
)
DE_TIP_2 = (
    "2. Größenangaben dienen zur Orientierung. Geringfügige Abweichungen sind möglich."
)
US_TIP_1 = (
    "1. Due to variations in screens and lighting conditions, slight color "
    "differences may occur, which is normal. Please refer to the actual product."
)
US_TIP_2 = (
    "2. Measurements are for reference only. Slight variations are possible."
)

PROMISE_PATTERNS = {
    "US": (
        r"\bwarrant(?:y|ies)\b", r"\bguarantee(?:d|s)?\b", r"\brefund(?:s|ed)?\b",
        r"\bmoney[\s-]?back\b", r"\blifetime\s+(?:replacement|support)\b",
        r"\bcontact\s+us\b", r"\bcustomer\s+(?:service|support)\b",
    ),
    "DE": (
        r"\bgarantie\w*\b", r"\bgew(?:ä|a)hrleistung\w*\b", r"\berstattung\w*\b",
        r"\bgeld[\s-]?zur(?:ü|u)ck\b", r"\blebenslang\w*\s+(?:ersatz|support)\b",
        r"\bkontaktieren\s+sie\s+uns\b", r"\bkundenservice\b",
    ),
}

META_LANGUAGE_PATTERNS = (
    r"\baccording\s+to\s+(?:the\s+)?(?:provided|source)\s+(?:data|information)\b",
    r"\btarget\s+sku\b",
    r"\brelevant\s+(?:information|details)\b",
    r"\bdie\s+angaben\s+beziehen\s+sich\b",
    r"\brelevanten\s+angaben\b",
    r"\blaut\s+den\s+(?:bereitgestellten\s+)?daten\b",
    r"\bziel[\s-]?sku\b",
    r"\bquelldaten\b",
)

REGULATED_FILTER_PATTERNS = (
    ("HEPA", r"\b(?:true[\s-]+)?hepa\b"),
    ("H13/H14", r"\bh(?:13|14)\b"),
    (
        "allergy suitability",
        r"\b(?:allergy[\s-]?friendly|allergikergeeignet\w*|für\s+allergiker\s+geeignet|suitable\s+for\s+allergy\s+sufferers)\b",
    ),
)

BULLET_PROHIBITED_PATTERNS = {
    "US": (
        ("environmental claim", r"\b(?:eco[\s-]?friendly|environmentally[\s-]?friendly)\b"),
        ("antibacterial claim", r"\b(?:anti[\s-]?bacterial|anti[\s-]?microbial)\b"),
        ("bamboo wording", r"\bbamboo\b"),
        ("soy wording", r"\b(?:soy|soya)\b"),
    ),
    "DE": (
        ("environmental claim", r"\bumweltfreundlich\w*\b"),
        ("antibacterial claim", r"\b(?:antibakteriell\w*|antimikrobiell\w*)\b"),
        ("bamboo wording", r"\bbambus\w*\b"),
        ("soy wording", r"\bsoja\w*\b"),
    ),
}

TITLE_STOP = {
    "a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or",
    "the", "to", "with",
    "am", "an", "auf", "aus", "bei", "bis", "der", "die", "das", "den", "dem",
    "des", "ein", "eine", "einer", "einem", "einen", "für", "im", "mit", "und",
    "oder", "von", "zu", "zum", "zur",
}

STYLE_STOP = TITLE_STOP | {
    "this", "that", "these", "those", "is", "are", "has", "have", "from",
    "in", "on", "at", "by", "as", "it", "its", "not", "your", "you",
    "dieser", "diese", "dieses", "ist", "sind", "hat", "haben", "aus", "im",
    "am", "an", "auf", "nicht", "ihr", "ihre",
}

FIELD_ALIASES = {
    "title": "Title",
    "item highlights": "Product Highlights",
    "product highlights": "Product Highlights",
    "highlights": "Product Highlights",
    "bullet 1": "Bullet 1",
    "bullet 2": "Bullet 2",
    "bullet 3": "Bullet 3",
    "bullet 4": "Bullet 4",
    "bullet 5": "Bullet 5",
    "description": "Description",
    "features": "Description",
    "specifications": "Description",
    "package includes": "Description",
    "care": "Description",
    "produktmerkmale": "Description",
    "spezifikationen": "Description",
    "lieferumfang": "Description",
    "pflege": "Description",
}

NEGATIVE_SOURCE_RE = re.compile(
    r"\b(?:not|no|without|do\s+not|does\s+not|cannot|non[\s-]|nicht|kein\w*|ohne)\b",
    re.IGNORECASE,
)
NEGATIVE_ZH_RE = re.compile(r"(?:不|非|无|未|勿|没|禁|不能|不可|仅限|只适用)")
# Idiomatic Chinese renders specific compound negations with 防/免 rather than
# a standalone negative (non-slip -> 防滑, no-drill -> 免打孔, ohne Werkzeug -> 免工具).
# Pair each source form with its exact Chinese counterpart so unrelated 防/免
# words (such as 免费 or 防刮) cannot mask an untranslated negation.
IDIOMATIC_NEGATION_PAIRS = (
    (r"\b(?:non|no)[\s-]slip\b", r"防滑"),
    (r"\b(?:non|no)[\s-]skid\b", r"防滑"),
    (r"\b(?:non|no)[\s-]stick\b", r"(?:防粘|不粘)"),
    (r"\b(?:non|no)[\s-]spill\b", r"(?:防漏|防溢|防洒)"),
    (r"\b(?:non|no)[\s-]drip\b", r"(?:防滴|防漏)"),
    (r"\b(?:non|no)[\s-]leak\b", r"防漏"),
    (r"\b(?:ohne\s+auslaufen|ohne\s+tropfen|kein\s+tropfen)\b", r"(?:防漏|防滴)"),
    (r"\b(?:non|no)[\s-]scratch\b", r"(?:防刮|防划)"),
    (r"\b(?:non|no)[\s-]rust\b", r"防锈"),
    (r"\b(?:non|no)[\s-]fog\b", r"防雾"),
    (r"\b(?:non|no)[\s-]glare\b", r"防眩"),
    (r"\b(?:non|no)[\s-]static\b", r"防静电"),
    (r"\b(?:non|no)[\s-]fade\b", r"防褪色"),
    (r"\b(?:non|no)[\s-](?:kink|tangle)\b", r"(?:防缠绕|防打结)"),
    (r"\b(?:no[\s-]drill\w*|without\s+drill\w*|ohne\s+bohren)\b", r"免打孔"),
    (r"\b(?:no[\s-]punch\w*|without\s+punch\w*)\b", r"免打孔"),
    (r"\b(?:no[\s-]tools?|without\s+(?:any\s+)?tools?|ohne\s+(?:zusätzliches\s+)?werkzeug\w*)\b", r"免工具"),
    (r"\b(?:no[\s-]assembly|without\s+assembly|ohne\s+montage)\b", r"免安装"),
    (r"\b(?:no[\s-]nail\w*|without\s+nails?|ohne\s+n(?:ä|a)gel)\b", r"免钉"),
    (r"\b(?:no[\s-]glue|without\s+glue|ohne\s+kleb\w*)\b", r"免胶"),
    (r"\b(?:no[\s-]rinse|without\s+rinsing|ohne\s+ausspülen)\b", r"(?:免洗|免冲洗)"),
    (r"\b(?:no[\s-]wash|without\s+washing)\b", r"免洗"),
    (r"\b(?:no[\s-]iron\w*|without\s+ironing|ohne\s+bügeln)\b", r"(?:免熨烫|免烫)"),
)
SIZE_OR_ITEM_NO_RE = re.compile(r"\bno\.\s*\d+\b", re.IGNORECASE)
NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9])(?<!\d[.,])"
    r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)"
    r"(?![A-Za-z0-9])(?![.,]\d)"
)
IN_PREPOSITION_FOLLOW_RE = re.compile(
    r"^(?:\s*-\s*(?:\d+|one\b)|"
    r"\s+(?:\d+|one|a|an|the|each|every|total|stock|"
    r"seconds?|minutes?|hours?|days?|weeks?|months?|years?|"
    r"black|white|silver|gray|grey|red|blue|green|yellow|pink|purple|orange|brown|gold|beige|clear|matte|"
    r"schwarz\w*|weiß\w*|weiss\w*|silber\w*|grau\w*|rot\w*|blau\w*|grün\w*|gelb\w*|rosa|braun\w*|gold\w*|beige|"
    r"kitchen|bath(?:room)?|bedroom|office|home|garden|garage|car|outdoor|indoor|place|use|size|pack|set|box|bag|bulk|"
    r"küche|bad|büro|haushalt|garten|auto|set|paket|box|"
    r"einem|einer|ein|den|dem|der|die|das|deutschland|europa)\b)",
    re.IGNORECASE,
)
WIRELESS_G_RE = re.compile(r"^(?:2\.4|5\.8|[23456])G$")
PACKAGE_SPEC_RE = re.compile(
    r"(?:"
    r"\b\d+\s*-\s*in\s*-\s*\d+\b|"
    r"\b\d+\s+in\s+1\b|"
    r"\b(?:201|304L?|316L?|430|18/8|18/10)(?:er)?(?:[\s-]+grade)?(?=\s*(?:stainless[\s-]+steel|edelstahl\w*|steel|stahl)\b)|"
    r"\b(?:series|serie|model|modell|gen|generation|version|type|typ|grade|class|klasse|stage|stufe|level|no\.?|nr\.?|size|größe|gr\.?)\s*#?\s*\d+(?:[.,]\d+)?\b|"
    r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)?\s*-?\s*(?:°\s*)?"
    r"(?:watt(?:s)?|kw|volt(?:s)?|amp(?:s)?|mah|ma|ah|wh|kwh|hz|khz|mhz|ghz|rpm|psi|bar|lm|lumen(?:s)?|lux|db|kelvin|w|v|k)(?![A-Za-zµμ])"
    r")",
    re.IGNORECASE,
)
# Source and translation use the same vocabulary so adding an alias cannot
# accidentally enable a unit on only one side of the comparison.
UNIT_ALIASES = {
    "um": ("µm", "μm", "微米"),
    "mm": ("mm", "millimeter", "millimeters", "millimetre", "millimetres", "毫米"),
    "cm": ("cm", "centimeter", "centimeters", "centimetre", "centimetres", "zentimeter", "厘米"),
    "m": ("m", "meter", "meters", "metre", "metres", "米"),
    "km": ("km", "kilometer", "kilometers", "kilometre", "kilometres", "千米", "公里"),
    "mg": ("mg", "milligram", "milligrams", "milligramm", "毫克"),
    "g": ("g", "gram", "grams", "gramm", "克"),
    "kg": ("kg", "kilogram", "kilograms", "kilogramm", "千克", "公斤"),
    "ml": ("ml", "milliliter", "milliliters", "millilitre", "millilitres", "毫升"),
    "cl": ("cl", "centiliter", "centiliters", "厘升"),
    "l": ("l", "liter", "liters", "litre", "litres", "升"),
    "oz": ("oz", "ounce", "ounces", "unze", "unzen", "盎司"),
    "lb": ("lb", "lbs", "pound", "pounds", "pfund", "磅"),
    "in": ("in", "inch", "inches", "zoll", "英寸"),
    "ft": ("ft", "foot", "feet", "fuß", "英尺"),
    "c": ("c", "°c", "℃", "摄氏"), "f": ("f", "°f", "℉", "华氏"),
    "w": ("w", "watt", "watts", "瓦", "瓦特"),
    "kw": ("kw", "kilowatt", "kilowatts", "千瓦"),
    "v": ("v", "volt", "volts", "伏", "伏特"),
    "a": ("A", "amp", "amps", "ampere", "amperes", "安培", "安"),
    "ma": ("ma", "milliamp", "milliamps", "毫安"),
    "ah": ("ah", "安时"), "mah": ("mah", "毫安时"),
    "wh": ("wh", "瓦时"), "kwh": ("kwh", "千瓦时", "度电"),
    "hz": ("hz", "hertz", "赫兹"), "khz": ("khz", "千赫兹"),
    "mhz": ("mhz", "兆赫兹"), "ghz": ("ghz", "吉赫兹"),
}
UNIT_CANONICAL = {
    alias.casefold(): name for name, aliases in UNIT_ALIASES.items() for alias in aliases
}


def _unit_pattern(names, *, latin_only=False):
    aliases = {alias for key in names for alias in UNIT_ALIASES[key]
               if not latin_only or re.fullmatch(r"[a-zA-Zµμß]+", alias)}
    # Uppercase A denotes amperes. Lowercase a is also an English article.
    return "|".join("(?-i:A)" if alias == "A" else re.escape(alias)
                    for alias in sorted(aliases, key=lambda a: (-len(a), a)))


TRANSLATED_UNIT_PATTERN = _unit_pattern(UNIT_ALIASES)
UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)\s*-?\s*(?:°\s*)?"
    rf"({_unit_pattern(UNIT_ALIASES, latin_only=True)})(?![A-Za-zµμ])",
    re.IGNORECASE,
)
ZH_NUMERAL_CHARS = "零一二两三四五六七八九十百千万亿〇"
NUMBER_NEIGHBORS = rf"\d{ZH_NUMERAL_CHARS}"
# Do not accept a single digit from a compound number, decimal or fraction.
ZH_NUMBER_LEFT = rf"(?<![{NUMBER_NEIGHBORS}点])(?<![{NUMBER_NEIGHBORS}]分之)"
ZH_NUMBER_RIGHT = rf"(?![{NUMBER_NEIGHBORS}点]|分之[{NUMBER_NEIGHBORS}])"
TRANSLATED_MEASUREMENT_RE = re.compile(
    ZH_NUMBER_LEFT
    + rf"(?P<number>\d+(?:,\d{{3}})*(?:[.,]\d+)?|[零一二两三四五六七八九十])"
    + rf"(?:(?=千(?:克|米|瓦|赫兹))|{ZH_NUMBER_RIGHT})\s*-?\s*(?:°\s*)?"
    rf"(?P<unit>{TRANSLATED_UNIT_PATTERN})(?![A-Za-zµμ])",
    re.IGNORECASE,
)
ZH_NON_UNIT_FOLLOW = {
    "安": "装全静心放排定置防稳",
    "瓦": "片砖罐盆房",
    "米": "色白黄灰饭粥糊酒醋粒糕",
    "升": "级高温压降空华起腾值迁学班格职任旗堂帆",
    "克": "服隆制星扣勤己期日敌劳莱",
}
ZH_SHORT_UNIT_PATTERNS = {
    "m": rf"(?<![毫厘千])米(?![{ZH_NON_UNIT_FOLLOW['米']}])",
    "g": rf"(?<![毫千])克(?![{ZH_NON_UNIT_FOLLOW['克']}])",
    "l": rf"(?<![毫厘])升(?![{ZH_NON_UNIT_FOLLOW['升']}])",
}
DE_HINWEISE_HEADING_RE = re.compile(
    r"(?m)^[ \t]*(?:Wichtige\s+)?Hinweise[ \t]*:?[ \t]*$"
)
ZH_WARM_TIPS_HEADING_RE = re.compile(r"(?m)^[ \t]*温馨提示[ \t]*[:：]?[ \t]*$")
ZH_WARM_TIP_1_RE = re.compile(
    r"(?m)^[ \t]*1[.、．]?\s*由于[^\n]*(?:屏幕|显示器)[^\n]*(?:光照|光线)[^\n]*(?:条件)?不同[^\n]*$"
    r"|由于[^。\n]{0,30}(?:屏幕|显示器|光照|光线)[^。\n]{0,30}(?:条件)?不同[^。\n]*[。.]?(?:\s*请以实际产品为准[。.]?)?"
)
ZH_WARM_TIP_2_RE = re.compile(
    r"(?m)^[ \t]*2[.、．]?\s*(?:所有)?尺寸仅供参考[，。；]可能存在轻微偏差。$"
)
ZH_ABSENCE_PREFIX = r"(?:(?:本|该|此)?(?:产品|商品|套装|包装|清单|单品|款))?(?:均)?"

ZH_DIGITS = {
    "0": "零", "1": "一", "2": "二", "3": "三", "4": "四",
    "5": "五", "6": "六", "7": "七", "8": "八", "9": "九",
}

INDEFINITE_ARTICLE_WORDS = {
    "a", "an", "ein", "eine", "einen", "einem", "einer", "eines",
}
COUNT_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "ein": 1, "eine": 1, "einen": 1, "einem": 1, "einer": 1, "eines": 1,
    "eins": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "funf": 5,
    "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10,
}
ZH_COUNT_WORDS = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


@dataclass
class Result:
    level: str
    code: str
    message: str
    location: str = ""
    claim_id: str = ""


def tokens(text: str) -> list[str]:
    return kwfreq.tokens(text)


def phrase_count(text: str, phrase: str) -> int:
    return kwfreq.phrase_count(text, phrase)


def keyword_phrases(item: dict[str, object]) -> list[str]:
    values = [str(item.get("phrase", "")).strip()]
    variants = item.get("variants", [])
    if isinstance(variants, list):
        values.extend(str(value).strip() for value in variants)
    result: list[str] = []
    seen: set[tuple[str, ...]] = set()
    for value in values:
        key = tuple(kwfreq.tokens(value))
        if value and key and key not in seen:
            seen.add(key)
            result.append(value)
    return result


def keyword_count(text: str, item: dict[str, object]) -> int:
    return kwfreq.alternative_phrase_count(text, keyword_phrases(item))


def keyword_override_reason_valid(reason: str) -> bool:
    return len(reason.strip()) >= 24 and not INVALID_KEYWORD_OVERRIDE_RE.search(reason)


def chinese_phrase_found(text: str, phrase: str) -> bool:
    """Keep CJK wording intact without borrowing part of an adjacent number."""
    normalized_text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))
    normalized_phrase = re.sub(r"\s+", "", unicodedata.normalize("NFKC", phrase))
    if not normalized_phrase:
        return False
    prefix = suffix = ""
    if normalized_phrase[0].isdigit() or normalized_phrase[0] in ZH_NUMERAL_CHARS:
        prefix = ZH_NUMBER_LEFT + r"(?<!\d[.,])"
    if normalized_phrase[-1].isdigit() or normalized_phrase[-1] in ZH_NUMERAL_CHARS:
        suffix = ZH_NUMBER_RIGHT + r"(?![.,]\d)"
    if not prefix and not suffix:
        return normalized_phrase in normalized_text
    return bool(re.search(prefix + re.escape(normalized_phrase) + suffix, normalized_text))


def phrase_found(text: str, phrase: str, match_mode: str) -> bool:
    text, phrase = (unicodedata.normalize("NFC", x) for x in (text, phrase))
    # CJK phrases must retain their characters.  The generic keyword tokenizer
    # intentionally extracts Latin/digit tokens, so using it for a Chinese
    # pending-term guard can reduce ``2个滤篮`` to just ``2`` and match an
    # unrelated numbered tip.
    if re.search(r"[\u3400-\u9fff]", phrase):
        return chinese_phrase_found(text, phrase)
    if match_mode == "substring":
        return phrase.casefold() in text.casefold()
    if match_mode == "phrase":
        return (
            phrase_count(text, phrase) > 0
            if tokens(phrase)
            else phrase.casefold() in text.casefold()
        )
    raise ValueError(f"unsupported match mode: {match_mode}")



def strict_phrase_found(text: str, phrase: str) -> bool:
    """Match a required visible phrase without crossing punctuation."""
    text, phrase = (unicodedata.normalize("NFC", x) for x in (text, phrase))
    if not phrase.strip():
        return False
    if re.search(r"[\u3400-\u9fff]", phrase):
        return chinese_phrase_found(text, phrase)
    normalized_text = JOINED_UNIT_RE.sub(" ", text or "")
    # Share complete numeric/model tokens with keyword counting, including M2.5.
    parts = kwfreq.tokens(phrase)
    if not parts:
        return phrase.casefold() in (text or "").casefold()
    prefix = rf"(?<![{kwfreq.TOKEN_CLASS}])"
    suffix = rf"(?![{kwfreq.TOKEN_CLASS}])"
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
        pattern += (r"['’]" if gap in ("'", "’") else r"[\s-]+") + re.escape(right[0])
    pattern += suffix
    return bool(re.search(pattern, normalized_text, re.IGNORECASE))

def string_list(value: object) -> list[str] | None:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        return None
    return [item.strip() for item in value if item.strip()]


def term_positions(text: str, term: str) -> list[int]:
    haystack = tokens(text)
    needle = tokens(term)
    if not needle or len(needle) > len(haystack):
        return []
    width = len(needle)
    return [
        index for index in range(len(haystack) - width + 1)
        if haystack[index:index + width] == needle
    ]


def _phrase_spans(text: str, phrase: str) -> list[tuple[int, int]]:
    """Return token or character spans for exact field-to-claim coverage."""
    if re.search(r"[\u3400-\u9fff]", phrase):
        haystack = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()
        needle = re.sub(r"\s+", "", unicodedata.normalize("NFKC", phrase)).casefold()
        if not needle:
            return []
        spans: list[tuple[int, int]] = []
        start = 0
        while True:
            position = haystack.find(needle, start)
            if position < 0:
                return spans
            spans.append((position, position + len(needle)))
            start = position + 1
    haystack = tokens(text)
    needle = tokens(phrase)
    if not needle:
        return []
    width = len(needle)
    return [
        (index, index + width)
        for index in range(len(haystack) - width + 1)
        if haystack[index:index + width] == needle
    ]


def _risk_claim_covered(
    field_text: str, risk_match: re.Match[str], confirmed_text: str
) -> bool:
    """Require a risk match to lie inside one complete confirmed mapping."""
    matched_text = risk_match.group(0)
    # Use the mapping's coordinate system, including Latin risks inside Chinese.
    chinese_mapping = bool(re.search(r"[\u3400-\u9fff]", confirmed_text))
    if re.search(r"[\u3400-\u9fff]", matched_text) and not chinese_mapping:
        return False
    if chinese_mapping:
        normalized_prefix = re.sub(r"\s+", "", unicodedata.normalize("NFKC", field_text[:risk_match.start()])).casefold()
        normalized_match = re.sub(r"\s+", "", unicodedata.normalize("NFKC", matched_text)).casefold()
        risk_start = len(normalized_prefix)
        risk_end = risk_start + len(normalized_match)
        confirmed_spans = _phrase_spans(field_text, confirmed_text)
    else:
        # Keep original offsets while splitting joined units exactly as tokens().
        token_spans: list[tuple[int, int]] = []
        unit_boundaries = [split.start() for split in JOINED_UNIT_RE.finditer(field_text)]
        for token_match in TOKEN_RE.finditer(field_text):
            boundaries = [token_match.start()]
            boundaries.extend(
                position for position in unit_boundaries
                if token_match.start() < position < token_match.end()
            )
            boundaries.append(token_match.end())
            token_spans.extend(zip(boundaries, boundaries[1:]))
        risk_tokens = [
            index for index, (start, end) in enumerate(token_spans)
            if end > risk_match.start() and start < risk_match.end()
        ]
        if not risk_tokens:
            return False
        risk_start, risk_end = risk_tokens[0], risk_tokens[-1] + 1
        confirmed_spans = _phrase_spans(field_text, confirmed_text)
    return any(
        confirmed_start <= risk_start and risk_end <= confirmed_end
        for confirmed_start, confirmed_end in confirmed_spans
    )


ZH_PACKAGE_MEASURE_WORDS = (
    "个|只|件|套|枚|组|对|把|根|条|片|张|支|块|颗|粒|盒|瓶|袋|卷|副|双|台|节|盏|顶|包|管|罐"
)


def display_field(name: str) -> str:
    return "Item Highlights" if name == "Product Highlights" else name


DE_PACK_RE = re.compile(r"(?<!\w)(?<!\d[.,])(\d+)er(?=[ \t‐‑-]+(?:set|pack)\b)", re.I)


def _strip_latin_non_count_specs(text: str, marketplace: str = "US") -> str:
    """Remove measurements, alloy grades, model/series numbers, and power specs."""
    cleaned = PACKAGE_SPEC_RE.sub(" ", text)
    if marketplace == "DE":
        cleaned = DE_PACK_RE.sub(r"\1", cleaned)
    chars = list(cleaned)
    for match in extract_measurement_matches(cleaned, marketplace):
        for idx in range(*match.span()):
            chars[idx] = " "
    return "".join(chars)


def _strip_translated_measurements(text: str, marketplace: str = "US") -> str:
    """Remove real translated measurements while keeping non-unit compounds intact."""
    chars = list(text)
    for match in TRANSLATED_MEASUREMENT_RE.finditer(text):
        if _non_translated_measurement(text, match, marketplace):
            continue
        for idx in range(*match.span()):
            chars[idx] = " "
    return "".join(chars)


def latin_counts_near_terms(
    text: str, terms: list[str], component_terms: list[str] | None = None,
    *, include_articles: bool = True,
    disclosure_pattern: re.Pattern[str] | None = None,
    marketplace: str = "US",
) -> list[int]:
    found: list[int] = []
    terms = [_strip_latin_non_count_specs(term, marketplace).strip() for term in terms]
    component_terms = [
        _strip_latin_non_count_specs(term, marketplace).strip()
        for term in (component_terms or terms)
    ]
    # A quantity in a preceding clause or sentence belongs to that clause's component.
    for line in text.splitlines():
        # Strip leading numbered-list markers ("1. ...") so Description items
        # are not misread as component quantities.
        line = re.sub(r"^\s*\d+\.\s+", "", line)
        for segment in re.split(r"[;!?]|(?<!\d)\.(?!\d)", line):
            # Ignore sizes only for quantity extraction; original copy still goes
            # through measurement and mapping checks. Never borrow another
            # component's quantity after removing an intervening size.
            segment_counts_articles = include_articles or bool(
                disclosure_pattern and disclosure_pattern.search(segment)
            )
            segment = _strip_latin_non_count_specs(segment, marketplace)
            haystack = tokens(segment)
            component_ends = [
                start + len(tokens(term))
                for term in component_terms
                for start in term_positions(segment, term)
            ]
            for term in terms:
                # A trailing pack size belongs to the preceding item, not to a later accessory.
                if term:
                    suffix = (rf"(?<!\w){re.escape(term)}(?!\w)[ \t,]*(?:im\s+)?"
                              r"(?:(\d+)[ \t‐‑-]*(?:pack|set)|(?:pack|set) of (\d+))(?=\s*[,.:()]|\s*$)")
                    for match in re.finditer(suffix, segment, re.I):
                        found.append(int(match[1] or match[2]))
                for start in term_positions(segment, term):
                    window_start = max(0, start - 4, *(end for end in component_ends if end <= start))
                    for index in range(start - 1, window_start - 1, -1):
                        token = haystack[index]
                        multiplier = re.fullmatch(r"(\d+)x", token)
                        if token.isdigit():
                            found.append(int(token))
                            break
                        if multiplier:
                            found.append(int(multiplier.group(1)))
                            break
                        if token in COUNT_WORDS:
                            if token in INDEFINITE_ARTICLE_WORDS and not segment_counts_articles:
                                continue
                            found.append(COUNT_WORDS[token])
                            break
    return found


ZH_PACKAGE_MODIFIER_CHARS = rf"[^\s，。；：、,.;:!?！？和与及跟\d{ZH_NUMERAL_CHARS}]{{0,6}}"


def chinese_counts_near_terms(text: str, terms: list[str], marketplace: str = "US") -> list[int | None]:
    found: list[int | None] = []
    terms = [_strip_translated_measurements(term, marketplace).strip() for term in terms]
    for segment in text.splitlines():
        segment = _strip_translated_measurements(segment, marketplace)
        for term in terms:
            if not term:
                continue
            escaped = re.escape(term)
            for match in re.finditer(rf"{escaped}[，, \t]*(\d+)\s*(?:件套|[件个只枚]装)", segment, re.I):
                found.append(int(match[1]))
            pattern = (
                ZH_NUMBER_LEFT
                + rf"(?P<count>\d+(?:[.,]\d+)?|[{ZH_NUMERAL_CHARS}]+"
                rf"(?:点[{NUMBER_NEIGHBORS}]+|分之[{NUMBER_NEIGHBORS}]+)?)"
                rf"\s*(?:(?:[x×]|(?:{ZH_PACKAGE_MEASURE_WORDS}))\s*{ZH_PACKAGE_MODIFIER_CHARS}\s*)?{escaped}"
            )
            for match in re.finditer(pattern, segment, re.IGNORECASE):
                raw = match.group("count")
                # None preserves an explicit unsupported quantity for both gates.
                found.append(int(raw) if raw.isdigit() else ZH_COUNT_WORDS.get(raw))
    return found


def package_absence_covered(text: str, expected: str, terms: list[str], language: str) -> bool:
    """Accept a mapped direct absence clause, without borrowing a negation."""
    def normalize(value: str) -> str:
        if language == "ZH":
            return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).casefold()
        return " ".join(tokens(value))

    names = "|".join(re.escape(normalize(term)) for term in terms)
    if language == "ZH":
        pattern = rf"{ZH_ABSENCE_PREFIX}(?:不含|不包含|未包含)(?:{names})"
    elif language == "DE":
        pattern = (
            rf"(?:(?:der|die|das) )?(?:{names})(?: ist| sind)? "
            rf"(?:nicht(?: im lieferumfang)?|im lieferumfang nicht) enthalten"
        )
    else:
        pattern = rf"(?:the )?(?:{names})(?: is| are)? not included"
    mapped = normalize(expected)
    if not re.fullmatch(pattern, mapped):
        return False
    # Keep decimal/model punctuation intact, and require every mention to be
    # its own complete mapped clause. A second positive mention cannot hide
    # inside the same field or a longer, ambiguous negative sentence.
    clauses = re.split(r"[;:\n()（）\[\]【】。；：，!?！？]|(?<!\d)[.,]|[.,](?!\d)", text)
    mentions = [
        clause for clause in clauses
        if any(phrase_found(clause, term, "phrase") for term in terms)
    ]
    if not mentions:
        return False
    if language == "ZH":
        prefixed_mapped = re.compile(rf"{ZH_ABSENCE_PREFIX}{re.escape(mapped)}")
        return all(
            normalize(clause) == mapped or bool(prefixed_mapped.fullmatch(normalize(clause)))
            for clause in mentions
        )
    return all(normalize(clause) == mapped for clause in mentions)


def validate_package_components(
    results: list[Result], data: dict[str, object], fields: dict[str, str],
    translated_fields: dict[str, str],
) -> None:
    listing_text = "\n".join(fields.values())
    raw_components = data.get("package_components", [])
    if not isinstance(raw_components, list):
        add(results, "FAIL", "PACKAGE_SCHEMA", "package_components must be a list")
        return
    component_terms = [
        term
        for item in raw_components if isinstance(item, dict)
        for key in ("source_singular", "source_plural")
        for term in (string_list(item.get(key, [])) or [])
    ]
    marketplace = str(data.get("marketplace", "")).strip().upper()
    disclosure_pattern = PACKAGE_DISCLOSURE_PATTERNS.get(marketplace)
    if disclosure_pattern and disclosure_pattern.search(listing_text) and not raw_components:
        add(
            results,
            "FAIL",
            "PACKAGE_COMPONENTS_REQUIRED",
            "package-content wording requires explicit package_components",
        )
    for index, raw in enumerate(raw_components, start=1):
        if not isinstance(raw, dict):
            add(results, "FAIL", "PACKAGE_SCHEMA", f"package component {index} must be an object")
            continue
        component = str(raw.get("component", "")).strip() or f"component {index}"
        singular = string_list(raw.get("source_singular", []))
        plural = string_list(raw.get("source_plural", []))
        translated_terms = string_list(raw.get("translation_terms", []))
        if singular is None or plural is None or translated_terms is None or not singular or not translated_terms:
            add(
                results, "FAIL", "PACKAGE_SCHEMA",
                f"{component}: source_singular and translation_terms must be non-empty lists; source_plural must be a list",
            )
            continue
        present = raw.get("present")
        count = raw.get("count")
        if not isinstance(present, bool):
            add(results, "FAIL", "PACKAGE_SCHEMA", f"{component}: present must be boolean")
            continue
        if count is not None and (isinstance(count, bool) or not isinstance(count, int) or count < 1):
            add(results, "FAIL", "PACKAGE_SCHEMA", f"{component}: count must be a positive integer or null")
            continue

        source_map = raw.get("listing_matches", {})
        translation_map = raw.get("translation_matches", {})
        if not isinstance(source_map, dict) or not isinstance(translation_map, dict):
            add(
                results, "FAIL", "PACKAGE_SCHEMA",
                f"{component}: listing_matches and translation_matches must be objects",
            )
            continue

        normalized_source_map: dict[str, str] = {}
        normalized_translation_map: dict[str, str] = {}
        for raw_location, raw_text in source_map.items():
            location = resolve_location(str(raw_location))
            expected = str(raw_text).strip()
            if not location or location not in fields or not expected:
                add(results, "FAIL", "PACKAGE_LOCATION", f"{component}: invalid source location match {raw_location!r}")
                continue
            normalized_source_map[location] = expected
            if not phrase_found(fields[location], expected, "phrase"):
                add(results, "FAIL", "PACKAGE_LOCATION", f"{component}: {expected!r} is absent from {display_field(location)}", location=location)
            if not any(phrase_found(expected, term, "phrase") for term in [*singular, *plural]):
                add(results, "FAIL", "PACKAGE_LOCATION", f"{component}: source match does not name the component", location=location)
        for raw_location, raw_text in translation_map.items():
            location = resolve_location(str(raw_location))
            expected = str(raw_text).strip()
            if not location or location not in translated_fields or not expected:
                add(results, "FAIL", "PACKAGE_TRANSLATION", f"{component}: invalid translation location match {raw_location!r}")
                continue
            normalized_translation_map[location] = expected
            if not phrase_found(translated_fields[location], expected, "phrase"):
                add(results, "FAIL", "PACKAGE_TRANSLATION", f"{component}: {expected!r} is absent from translated {display_field(location)}", location=location)
            if not any(phrase_found(expected, term, "phrase") for term in translated_terms):
                add(results, "FAIL", "PACKAGE_TRANSLATION", f"{component}: translation match does not name the component", location=location)

        if set(normalized_source_map) != set(normalized_translation_map):
            add(
                results, "FAIL", "PACKAGE_TRANSLATION",
                f"{component}: source and translation component locations differ",
            )

        source_terms = [*singular, *plural]
        source_component_locations = {
            location for location, text in fields.items()
            if any(phrase_found(text, term, "phrase") for term in source_terms)
        }
        translation_component_locations = {
            location for location, text in translated_fields.items()
            if any(phrase_found(text, term, "phrase") for term in translated_terms)
        }
        source_found = bool(source_component_locations)
        translation_found = bool(translation_component_locations)
        if not present:
            if count is not None:
                add(results, "FAIL", "PACKAGE_PRESENCE", f"{component}: absent component must use count null")
            for locations, matches, texts, terms, language in (
                (source_component_locations, normalized_source_map, fields, source_terms, marketplace),
                (translation_component_locations, normalized_translation_map, translated_fields, translated_terms, "ZH"),
            ):
                if locations != set(matches):
                    add(results, "FAIL", "PACKAGE_PRESENCE", f"{component}: every absence statement needs a complete location match")
                for location in locations:
                    if not package_absence_covered(texts[location], matches.get(location, ""), terms, language):
                        add(results, "FAIL", "PACKAGE_PRESENCE", f"{component}: component mention is not a complete mapped absence clause", location=location)
            continue
        for texts, terms, language in ((fields, source_terms, marketplace), (translated_fields, translated_terms, "ZH")):
            for loc, text in texts.items():
                for clause in re.split(r"[;:\n()（）\[\]【】。；：，!?！？]|(?<!\d)[.,]|[.,](?!\d)", text):
                    if package_absence_covered(clause, clause, terms, language):
                        add(results, "FAIL", "PACKAGE_PRESENCE", f"{component}: contradicts confirmed presence", location=loc)
        if not normalized_source_map or not normalized_translation_map:
            add(
                results, "FAIL", "PACKAGE_LOCATION",
                f"{component}: present component requires source and translation location matches",
            )
        if not source_found:
            add(results, "FAIL", "PACKAGE_PRESENCE", f"{component}: present component is absent from source listing")
        if not translation_found:
            add(results, "FAIL", "PACKAGE_TRANSLATION", f"{component}: component is absent from Chinese translation")

        if source_component_locations != set(normalized_source_map):
            add(
                results, "FAIL", "PACKAGE_LOCATION",
                f"{component}: every source field containing the component needs a listing match; "
                f"check {sorted(display_field(loc) for loc in source_component_locations.symmetric_difference(normalized_source_map))}",
            )
        if translation_component_locations != set(normalized_translation_map):
            add(
                results, "FAIL", "PACKAGE_TRANSLATION",
                f"{component}: every translated field containing the component needs a translation match; "
                f"check {sorted(display_field(loc) for loc in translation_component_locations.symmetric_difference(normalized_translation_map))}",
            )

        mapped_source_text = "\n".join(
            fields[location] for location in source_component_locations
        )
        mapped_translation_text = "\n".join(
            translated_fields[location] for location in translation_component_locations
        )
        source_counts = latin_counts_near_terms(
            mapped_source_text,
            source_terms,
            component_terms,
            include_articles=(count is None or count == 1),
            disclosure_pattern=disclosure_pattern,
            marketplace=marketplace,
        )
        translated_counts = chinese_counts_near_terms(
            mapped_translation_text, translated_terms, marketplace=marketplace,
        )
        plural_found = any(phrase_found(mapped_source_text, term, "phrase") for term in plural)
        if count is None:
            if source_counts or translated_counts or plural_found:
                add(
                    results, "FAIL", "PACKAGE_COUNT_UNKNOWN",
                    f"{component}: unknown quantity must not use a number or source-language plural",
                )
            continue
        if count not in source_counts or any(value != count for value in source_counts):
            add(results, "FAIL", "PACKAGE_COUNT", f"{component}: source copy does not express only the confirmed count {count}")
        if count not in translated_counts or any(value != count for value in translated_counts):
            add(results, "FAIL", "PACKAGE_COUNT_TRANSLATION", f"{component}: Chinese translation does not express only the confirmed count {count}")


def resolve_location(name: str) -> str | None:
    return FIELD_ALIASES.get(name.strip().casefold())


def _compatibility_target_pattern(target: str) -> str:
    folded = target.casefold()
    escaped = re.escape(folded)
    prefix = r"(?<![^\W_])" if folded and folded[0].isalnum() else ""
    suffix = r"(?![^\W_])" if folded and folded[-1].isalnum() else ""
    return f"{prefix}{escaped}{suffix}"


def compatible_target_ok(marketplace: str, text: str, target: str) -> bool:
    value = text.casefold()
    target_pat = _compatibility_target_pattern(target)
    if not re.search(target_pat, value):
        return True
    if marketplace == "US" and re.search(r"\b(?:fit|fits)\s+for\b", value):
        return False
    relation = (
        r"(?:compatible\s+with|for|fits)"
        if marketplace == "US"
        else r"(?:kompatibel\s+mit|passend\s+für|für)"
    )
    for match in re.finditer(target_pat, value):
        clause_start = max(
            value.rfind(";", 0, match.start()), value.rfind(".", 0, match.start()),
            value.rfind(":", 0, match.start()), value.rfind("\n", 0, match.start()),
        ) + 1
        prefix = value[clause_start:match.end()]
        if not re.search(rf"\b{relation}\s+(?:(?:the|die|das|den)\s+)?{target_pat}", prefix):
            return False
    return True


def normalize_numeric_token(value: str, marketplace: str = "US") -> str:
    if marketplace == "DE" and re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", value):
        value = value.replace(".", "").replace(",", ".")
    elif marketplace != "DE" and re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", value):
        value = value.replace(",", "")
    else:
        value = value.replace(",", ".")
    return value.rstrip("0").rstrip(".") if "." in value else value


def _non_measurement(
    text: str, match: re.Match[str], number_group: int | str, unit_group: int | str,
    marketplace: str = "US",
) -> bool:
    """Skip ``in`` used as a preposition (DE, 3-in-1, 2026 in, 2 in black) and wireless ``5G``."""
    raw_num = match.group(number_group)
    raw_unit = match.group(unit_group)
    if raw_unit.casefold() == "in":
        if marketplace == "DE":
            return True
        if IN_PREPOSITION_FOLLOW_RE.match(text[match.end():]):
            return True
        gap = text[match.end(number_group):match.start(unit_group)]
        if gap and gap.isspace() and re.fullmatch(r"(?:19|20)\d{2}", raw_num):
            return True
    return raw_unit == "G" and bool(WIRELESS_G_RE.fullmatch(match.group(0)))


def _non_translated_measurement(
    text: str, match: re.Match[str], marketplace: str = "US",
) -> bool:
    """Skip non-measurement prepositions, wireless bands, and ZH compounds like 米色/升级."""
    if _non_measurement(text, match, "number", "unit", marketplace):
        return True
    raw_unit = match.group("unit")
    blocked_next = ZH_NON_UNIT_FOLLOW.get(raw_unit)
    if blocked_next and match.end() < len(text) and text[match.end()] in blocked_next:
        return True
    return False


def extract_measurement_matches(
    text: str, marketplace: str = "US"
) -> list[re.Match[str]]:
    source = text or ""
    return [
        match for match in UNIT_RE.finditer(source)
        if not _non_measurement(source, match, 1, 2, marketplace)
    ]


def normalized_numbers(text: str, marketplace: str = "US") -> list[str]:
    # Mask complete number-unit spans before generic extraction so ``8.66in``
    # contributes only ``8.66`` rather than the spurious prefix ``8``.
    masked = list(text or "")
    unit_values: list[str] = []
    for match in extract_measurement_matches(text or "", marketplace):
        unit_values.append(normalize_numeric_token(match.group(1), marketplace))
        for index in range(*match.span()):
            masked[index] = " "
    values = [
        normalize_numeric_token(value, marketplace)
        for value in NUMBER_RE.findall("".join(masked))
    ]
    values.extend(unit_values)
    return values


def canonical_unit(value: str) -> str:
    folded = value.casefold()
    return UNIT_CANONICAL.get(folded, folded)


def translated_unit_present(translated: str, unit: str) -> bool:
    canonical = canonical_unit(unit)
    short_pattern = ZH_SHORT_UNIT_PATTERNS.get(canonical)
    if short_pattern and re.search(short_pattern, translated):
        return True
    for alias in UNIT_ALIASES[canonical]:
        if alias in {"米", "克", "升"}:
            continue
        if re.fullmatch(r"[A-Za-zµμ]+", alias):
            if re.search(
                rf"(?<![A-Za-zµμ]){re.escape(alias)}(?![A-Za-zµμ])",
                translated,
                re.IGNORECASE,
            ):
                return True
        elif alias.casefold() in translated.casefold():
            return True
    return False


def translated_measurement_pairs(
    text: str, marketplace: str = "US",
) -> list[tuple[str, str]]:
    reverse_digits = {value: key for key, value in ZH_DIGITS.items()}
    reverse_digits["两"] = "2"
    reverse_digits["十"] = "10"
    pairs: list[tuple[str, str]] = []
    for match in TRANSLATED_MEASUREMENT_RE.finditer(text):
        # Mirror the source-side filter so a literal "3-in-1", "5G", or Chinese
        # compound ("米色", "升级", "克服") is not counted as a measurement pair.
        if _non_translated_measurement(text, match, marketplace):
            continue
        raw_number = normalize_numeric_token(match.group("number"), "US")
        number = reverse_digits.get(raw_number, raw_number)
        unit = canonical_unit(match.group("unit"))
        pairs.append((number, unit))
    return pairs


def translated_field_values(
    translations: object, full_listing: bool
) -> dict[str, str]:
    if not isinstance(translations, dict):
        return {}
    result = {
        "Title": str(translations.get("title", "")).strip(),
        "Product Highlights": str(translations.get("highlights", "")).strip(),
    }
    if not full_listing:
        return result
    raw_bullets = translations.get("bullets", [])
    if isinstance(raw_bullets, list):
        result.update({
            f"Bullet {index}": str(value).strip()
            for index, value in enumerate(raw_bullets[:5], start=1)
        })
    result["Description"] = str(translations.get("description", "")).strip()
    return result


def translated_number_present(number: str, translated: str, translated_numbers: list[str]) -> bool:
    normalized = normalize_numeric_token(number, "US")
    if normalized in translated_numbers:
        return True
    if re.fullmatch(r"\d", normalized):
        chinese_digit = "[二两]" if normalized == "2" else ZH_DIGITS[normalized]
        return bool(re.search(
            ZH_NUMBER_LEFT + chinese_digit + ZH_NUMBER_RIGHT,
            translated,
        ))
    if normalized == "10":
        return bool(re.search(ZH_NUMBER_LEFT + "十" + ZH_NUMBER_RIGHT, translated))
    return False


def _mapped_numeric_model(
    field_text: str, phone_match: re.Match[str], mappings: list[str],
) -> bool:
    """Exempt only a labeled, mapped numeric model at this exact occurrence."""
    if not mappings or not phone_match.group(0).isascii() or not phone_match.group(0).isdigit():
        return False
    for model_match in NUMERIC_MODEL_RE.finditer(field_text):
        if model_match.span("number") != phone_match.span():
            continue
        clause_start = max(
            field_text.rfind(";", 0, model_match.start()),
            field_text.rfind("\n", 0, model_match.start()),
        ) + 1
        clause_end = re.search(r"[;\n]", field_text[model_match.end():])
        clause = field_text[clause_start:(
            model_match.end() + clause_end.start() if clause_end else len(field_text)
        )]
        return not MODEL_CONTACT_RE.search(clause) and any(
            _risk_claim_covered(field_text, model_match, mapping)
            for mapping in mappings
        )
    return False


def _strip_description_tips_source(text: str) -> str:
    cleaned = text
    for tip in (US_TIP_1, US_TIP_2, DE_TIP_1, DE_TIP_2):
        cleaned = cleaned.replace(tip, "")
    cleaned = re.sub(r"(?im)^[ \t]*Warm\s+Tips[ \t]*:?[ \t]*$", "", cleaned)
    cleaned = DE_HINWEISE_HEADING_RE.sub("", cleaned)
    return cleaned


def _strip_description_tips_zh(text: str) -> str:
    cleaned = ZH_WARM_TIP_1_RE.sub("", text)
    cleaned = ZH_WARM_TIP_2_RE.sub("", cleaned)
    cleaned = ZH_WARM_TIPS_HEADING_RE.sub("", cleaned)
    return cleaned


def _is_unit_spec_not_phone(field_text: str, match: re.Match[str]) -> bool:
    """Exempt slash dimensions and ascending numeric ranges followed by a unit."""
    matched = match.group(0)
    trailing = field_text[match.end():]
    if not SLASH_UNIT_FOLLOW_RE.match(trailing):
        return False
    clause_start = max(
        field_text.rfind(";", 0, match.start()),
        field_text.rfind("\n", 0, match.start()),
    ) + 1
    clause_end = re.search(r"[;\n]", trailing)
    clause = field_text[clause_start:(
        match.end() + clause_end.start() if clause_end else len(field_text)
    )]
    if MODEL_CONTACT_RE.search(clause):
        return False
    if SLASH_DIMENSION_RE.fullmatch(matched):
        return True
    range_match = NUMERIC_RANGE_RE.fullmatch(matched)
    if range_match:
        low = float(range_match.group("low").replace(",", "."))
        high = float(range_match.group("high").replace(",", "."))
        return low < high
    return False


DIMENSIONS_RE = re.compile(
    r"(?<![a-z0-9.,])((?:\d+(?:[.,]\d+)?\s*[x×*]\s*){1,3}\d+(?:[.,]\d+)?)"
    rf"\s*({_unit_pattern(('mm', 'cm', 'in', 'ft', 'm'))})(?![a-z])", re.I
)


# A pack count does not share the volume/weight of the item that follows.
PACK_MULTIPLIER_RE = re.compile(
    r"(?<![a-z0-9.,])(\d+)\s*[x×*]\s*"
    rf"(?=\d+(?:[.,]\d+)?\s*(?:{_unit_pattern(('mg','g','kg','oz','lb','ml','cl','l'))})(?![a-z]))",
    re.I,
)
VERSION_RE = re.compile(
    r"\b(?:version|ver\.?|usb|bluetooth|firmware|v|modell?(?:nummer)?|teilenummer|"
    r"(?:model|part)\s+(?:number|no\.?))\s*[:#-]?\s*(\d+(?:[.,]\d+)+)(?![a-z0-9]|[.,]\d)",
    re.I,
)
DECIMAL_ID_RE = re.compile(r"(?<![\d.,])\d+(?:[.,]\d+)+(?!\d|[.,]\d)")


def expand_dimensions(text: str, marketplace: str = "US") -> str:
    """Treat a trailing unit as shared by the dimensions in e.g. 10x20 cm."""
    def expand(match: re.Match[str]) -> str:
        values = re.split(r"\s*[xX×*]\s*", match[1])
        if _non_measurement(text, match, 1, 2, marketplace):
            return " × ".join(values) + " " + match[2]
        return " × ".join(f"{value} {match[2]}" for value in values)
    text = re.sub(r"(?<=\d)(\s*[xX×*]\s*)[长宽高深]\s*(?=\d)", r"\1", text)
    return PACK_MULTIPLIER_RE.sub(r"\1 × ", DIMENSIONS_RE.sub(expand, text))


def translation_consistency(
    results: list[Result], field: str, source: str, translated: str,
    compatibility_targets: list[str], marketplace: str = "US",
) -> None:
    label = display_field(field)
    if not translated.strip():
        add(results, "FAIL", "TRANSLATION_EMPTY", f"{label} Chinese translation is blank", location=field)
        return
    # A version suffix is significant even when the same number occurs as a measurement.
    # Remove measurements before matching versions so the V in "24 V 1.0 A"
    # cannot introduce a version, and adjacent capacities stay separate.
    versions = VERSION_RE.findall(_strip_translated_measurements(source, marketplace))
    pack_counts = PACK_MULTIPLIER_RE.findall(source)
    if marketplace == "DE":
        pack_counts.extend(DE_PACK_RE.findall(source))
    raw_source, raw_translation = source, translated
    source = expand_dimensions(source, marketplace)
    translated = expand_dimensions(translated, marketplace)
    if versions or pack_counts:
        non_measures = _strip_translated_measurements(translated, marketplace)
        identifiers = DECIMAL_ID_RE.findall(non_measures)
        for token in Counter(versions) - Counter(identifiers):
            add(results, "FAIL", "TRANSLATION_NUMBER",
                f"{label} translation is missing model or version {token}", location=field)
        if pack_counts:
            counts = normalized_numbers(non_measures)
            for count in pack_counts:
                if not translated_number_present(count, non_measures, counts):
                    add(results, "FAIL", "TRANSLATION_NUMBER",
                        f"{label} translation is missing pack count {count}", location=field)
    source_numbers = normalized_numbers(source, marketplace)
    translated_numbers = normalized_numbers(translated, "US")
    translated_pairs = translated_measurement_pairs(translated, marketplace)
    translated_numbers.extend(number for number, _ in translated_pairs)
    if versions:
        translated_numbers.extend(normalize_numeric_token(value) for value in identifiers)
    for number in source_numbers:
        if not translated_number_present(number, translated, translated_numbers):
            add(results, "FAIL", "TRANSLATION_NUMBER", f"{label} translation is missing number {number}", location=field)
    measurement_matches = extract_measurement_matches(source, marketplace)
    for match in measurement_matches:
        number, unit = match.group(1), match.group(2)
        normalized = normalize_numeric_token(number, marketplace)
        if (
            not translated_number_present(normalized, translated, translated_numbers)
            or not translated_unit_present(translated, unit)
        ):
            add(results, "FAIL", "TRANSLATION_UNIT", f"{label} translation is missing {number} {unit}", location=field)
    source_pairs = [
        (normalize_numeric_token(match.group(1), marketplace), canonical_unit(match.group(2)))
        for match in measurement_matches
    ]
    if Counter(source_pairs) != Counter(translated_pairs):
        add(
            results,
            "FAIL",
            "TRANSLATION_UNIT",
            f"{label} translation does not preserve number-unit pairs",
            location=field,
        )
    elif source_pairs != translated_pairs and (
            DIMENSIONS_RE.search(raw_source) or DIMENSIONS_RE.search(raw_translation)):
        # Unit systems may be reordered, dimensions within one system may not.
        for unit in {u for _, u in source_pairs}:
            if [n for n, u in source_pairs if u == unit] != [n for n, u in translated_pairs if u == unit]:
                add(results, "FAIL", "TRANSLATION_DIMENSIONS",
                    f"{label} translation changes dimension order", location=field)
                break
    source, translated = raw_source, raw_translation
    source_counts = set(source_numbers)
    source_counts.update(pack_counts)
    source_counts.update(str(COUNT_WORDS[token]) for token in tokens(source) if token in COUNT_WORDS)
    for count, unit in re.findall(r"(\d+(?:[.,]\d+)?|[二两三四五六七八九十])\s*(个月|个|件|套|组|只|年|小时|天|次|包|片)",
                                  unicodedata.normalize("NFKC", translated)):
        if (str(ZH_COUNT_WORDS[count]) if count in ZH_COUNT_WORDS else normalize_numeric_token(count)) not in source_counts:
            add(results, "FAIL", "TRANSLATION_NUMBER", f"{label} translation introduces {count}{unit}", location=field)
    for target in compatibility_targets:
        if (target.casefold() in source.casefold()) != (target.casefold() in translated.casefold()):
            add(results, "FAIL", "TRANSLATION_TARGET", f"{label} translation differs for compatibility target {target!r}", location=field)
    # "No." inside a numeric model/size label means "number", not negation.
    raw_polarity_source = _strip_description_tips_source(source) if field == "Description" else source
    polarity_source = SIZE_OR_ITEM_NO_RE.sub("", NUMERIC_MODEL_RE.sub("", raw_polarity_source))
    # "不锈钢" (stainless steel) contains "不" as part of a material noun, not negation.
    # Strip fixed Warm Tips / 温馨提示 boilerplate on Description so "条件不同" cannot mask
    # a dropped negation in the product description body.
    raw_polarity_translated = _strip_description_tips_zh(translated) if field == "Description" else translated
    polarity_translated = raw_polarity_translated.replace("不锈钢", "")
    if (not NEGATIVE_SOURCE_RE.search(polarity_source)
            and re.search(r"不(?:适用|适合|可用于|可使用|允许|能用于)|禁止使用", polarity_translated)
            and not re.search(r"\b(?:only|avoid|unsuitable|incompatible|nur|vermeiden|ungeeignet)\b", polarity_source, re.I)):
        add(results, "FAIL", "TRANSLATION_POLARITY", f"{label} translation introduces a restriction", location=field)
    for feature, zh_name in ((r"microwave|mikrowelle", "微波炉"), (r"oven|backofen", "烤箱"),
                             (r"dishwasher|spülmaschine", "洗碗机"), (r"freezer|gefrierschrank", "冷冻室")):
        if NEGATIVE_ZH_RE.search(polarity_translated) and re.search(rf"\b(?:not|no|never|nicht|kein\w*)\b[^,.;]{{0,65}}\b(?:{feature})\b", polarity_source, re.I):
            if re.search(rf"(?:^|[，,。；、])\s*(?:可|适用|能)[^，,。；、]{{0,8}}{zh_name}", polarity_translated):
                add(results, "FAIL", "TRANSLATION_POLARITY", f"{label} reverses {zh_name} restriction", location=field)
    if NEGATIVE_SOURCE_RE.search(polarity_source) and not NEGATIVE_ZH_RE.search(polarity_translated):
        residual = polarity_source
        for source_pattern, zh_pattern in IDIOMATIC_NEGATION_PAIRS:
            if re.search(zh_pattern, polarity_translated):
                residual = re.sub(source_pattern, " ", residual, flags=re.IGNORECASE)
        if NEGATIVE_SOURCE_RE.search(residual):
            add(results, "FAIL", "TRANSLATION_POLARITY", f"{label} translation lacks a Chinese negative marker", location=field)


def repeated_content_token(text: str) -> tuple[str, int] | None:
    counts: dict[str, int] = {}
    for token in tokens(text):
        if len(token) < 4 or token in STYLE_STOP or token.isdigit():
            continue
        counts[token] = counts.get(token, 0) + 1
    if not counts:
        return None
    token, count = max(counts.items(), key=lambda item: item[1])
    return (token, count) if count >= 3 else None


def content_token_set(text: str) -> set[str]:
    return {
        token for token in tokens(text)
        if token not in STYLE_STOP and (len(token) >= 3 or token.isdigit())
    }


def overlap_ratio(left: str, right: str) -> tuple[float, set[str]]:
    a, b = content_token_set(left), content_token_set(right)
    if not a or not b:
        return 0.0, set()
    shared = a & b
    return len(shared) / min(len(a), len(b)), shared


def parse_target(value: object) -> tuple[int, int]:
    if type(value) is int:
        if value < 0:
            raise ValueError(f"Invalid keyword target: {value!r}")
        return value, value
    raw = str(value).strip()
    if re.fullmatch(r"\d+", raw):
        parsed = int(raw)
        return parsed, parsed
    match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", raw)
    if not match:
        raise ValueError(f"Invalid keyword target: {value!r}")
    lower, upper = int(match.group(1)), int(match.group(2))
    if lower > upper:
        raise ValueError(f"Keyword target lower bound exceeds upper bound: {value!r}")
    return lower, upper


def longest_common_run(left: str, right: str, exemptions=()) -> tuple[int, str]:
    a, b = tokens(left), tokens(right)
    if not a or not b:
        return 0, ""
    previous = [0] * (len(b) + 1)
    best_length = 0
    best_end = 0
    for index_a, token_a in enumerate(a, start=1):
        current = [0] * (len(b) + 1)
        for index_b, token_b in enumerate(b, start=1):
            if token_a == token_b:
                current[index_b] = previous[index_b - 1] + 1
                span = current[index_b]
                if (span and (index_a == len(a) or index_b == len(b) or a[index_a] != b[index_b])
                        and span > best_length and not any(
                            f" {' '.join(a[index_a-span:index_a])} " in f" {' '.join(tokens(value))} "
                            for value in exemptions
                        )):
                    best_length = current[index_b]
                    best_end = index_a
        previous = current
    return best_length, " ".join(a[best_end - best_length:best_end])


def add(
    results: list[Result], level: str, code: str, message: str,
    *, location: str = "", claim_id: str = "",
) -> None:
    results.append(Result(level, code, message, location, claim_id))


def validated_text(
    results: list[Result], data: dict[str, object], key: str, label: str
) -> str:
    value = data.get(key, "")
    if not isinstance(value, str):
        add(results, "FAIL", "FIELD_SCHEMA", f"{label} must be a string")
        return ""
    return value.strip()


def validate(data: dict[str, object], *, copy_sources=None, brand_leads=(), all_fields=True) -> list[Result]:
    results: list[Result] = []
    marketplace = str(data.get("marketplace", "")).upper().strip()
    scope = str(data.get("scope", "full_listing")).lower().strip() or "full_listing"
    if scope not in {"full_listing", "title_highlights"}:
        add(results, "FAIL", "SCOPE", "scope must be full_listing or title_highlights")
        scope = "full_listing"
    full_listing = scope == "full_listing"
    title = validated_text(results, data, "title", "Title")
    highlights = validated_text(
        results, data, "highlights", "Item Highlights"
    )
    description = validated_text(results, data, "description", "Description")
    raw_bullets = data.get("bullets", [])
    bullets: list[str] = []
    if not isinstance(raw_bullets, list):
        add(results, "FAIL", "BULLET_SCHEMA", "bullets must be a list of strings")
    else:
        for index, value in enumerate(raw_bullets, start=1):
            if not isinstance(value, str):
                add(
                    results, "FAIL", "BULLET_SCHEMA",
                    f"Bullet {index} must be a string",
                )
                bullets.append("")
            else:
                bullets.append(value.strip())

    if marketplace not in {"US", "DE"}:
        add(results, "FAIL", "MARKETPLACE", "marketplace must be US or DE")
    if full_listing and len(bullets) != 5:
        add(results, "FAIL", "BULLET_COUNT", f"expected 5 Bullets, got {len(bullets)}")
    if not full_listing:
        if "bullets" in data:
            add(results, "FAIL", "SCOPE_FIELD", "title_highlights must omit Bullets")
        if "description" in data:
            add(results, "FAIL", "SCOPE_FIELD", "title_highlights must omit Description")

    fields = {"Title": title, "Product Highlights": highlights}
    if full_listing:
        fields["Description"] = description
        fields.update({f"Bullet {index}": value for index, value in enumerate(bullets, start=1)})
    for name, value in fields.items():
        if ENCODED_ENTITY_RE.search(value):
            add(results, "FAIL", "ENCODED_ENTITY", f"{display_field(name)} contains an HTML entity; decode it before final output", location=name)
    raw_delivery_translations = data.get("translations", {})
    translated_fields_for_claims = translated_field_values(
        raw_delivery_translations, full_listing
    )
    required_fields = (
        ("Title", "Product Highlights", "Description")
        if full_listing else ("Title", "Product Highlights")
    )
    for required in required_fields:
        if not fields.get(required, "").strip():
            add(results, "FAIL", "REQUIRED_FIELD", f"{display_field(required)} must not be blank", location=required)
    for index, bullet in enumerate(bullets if full_listing else [], start=1):
        if not bullet:
            add(results, "FAIL", "REQUIRED_FIELD", f"Bullet {index} must not be blank", location=f"Bullet {index}")
    hard_limits = {
        "Title": 75,
        "Product Highlights": 125,
        "Bullet 1": 255,
        "Bullet 2": 255,
        "Bullet 3": 255,
        "Bullet 4": 255,
        "Bullet 5": 255,
        "Description": DESCRIPTION_LIMIT,
    }
    mobile_preferred_limits = {"Bullet 1": 145, "Bullet 2": 165}
    working_ranges = {
        "Bullet 1": (125, 140),
        "Bullet 2": (140, 160),
        "Bullet 3": (150, 200),
        "Bullet 4": (150, 200),
        "Bullet 5": (150, 200),
    }

    active_limits = (
        hard_limits if full_listing
        else {name: hard_limits[name] for name in ("Title", "Product Highlights")}
    )
    for name, limit in active_limits.items():
        length = len(fields.get(name, ""))
        label = display_field(name)
        if length > limit:
            add(results, "FAIL", "CHAR_LIMIT", f"{label} is {length}/{limit} characters", location=name)
        else:
            add(results, "PASS", "CHAR_LIMIT", f"{label} is {length}/{limit} characters")
    if full_listing and len(bullets) >= 2:
        first_two = len(bullets[0]) + len(bullets[1])
        add(
            results,
            "FAIL" if first_two > 320 else "PASS",
            "MOBILE_FIRST_TWO",
            f"Bullet 1 + 2 mobile total is {first_two}/320 characters",
            location="Bullet 1 + 2",
        )
        if not 270 <= first_two <= 300:
            add(
                results,
                "WARN",
                "WORKING_TARGET",
                "Bullet 1 + 2 is outside the 270-300 working target",
                location="Bullet 1 + 2",
            )

    for name, preferred in (mobile_preferred_limits.items() if full_listing else []):
        length = len(fields.get(name, ""))
        if length > preferred:
            add(
                results,
                "WARN",
                "MOBILE_DISTRIBUTION",
                f"{name} is {length}; mobile preferred allocation is {preferred} or less",
                location=name,
            )

    for name, (lower, upper) in (working_ranges.items() if full_listing else []):
        length = len(fields.get(name, ""))
        if length and not lower <= length <= upper:
            add(
                results,
                "WARN",
                "WORKING_TARGET",
                f"{name} is {length}; review against the {lower}-{upper} working target without adding filler",
                location=name,
            )

    first_highlight_alpha = next((char for char in highlights if char.isalpha()), "")
    if first_highlight_alpha and not first_highlight_alpha.isupper():
        add(
            results,
            "WARN",
            "HIGHLIGHTS_CAPITALIZATION",
            "Item Highlights does not start with a capitalized alphabetic word",
            location="Product Highlights",
        )
    # Periods may separate independent highlight clusters. Review only long
    # sentence-like segments; short clusters such as a function followed by a
    # scene or mode are valid and keep the field scannable.
    highlight_segments = [segment.strip() for segment in re.split(r"[.!?]\s+", highlights) if segment.strip()]
    if len(highlight_segments) > 1 and any(len(segment.split()) >= 14 for segment in highlight_segments):
        add(
            results, "WARN", "HIGHLIGHTS_LONG_SENTENCE",
            "Item Highlights contains a long sentence-like segment; keep independent clusters concise",
            location="Product Highlights",
        )

    for index, bullet in enumerate(bullets if full_listing else [], start=1):
        bullet_loc = f"Bullet {index}"
        if len(bullet) < 10:
            add(results, "FAIL", "BULLET_MIN_LENGTH", f"Bullet {index} is {len(bullet)}/10 characters", location=bullet_loc)
        if bullet.endswith(END_PUNCTUATION):
            add(results, "FAIL", "BULLET_END", f"Bullet {index} ends in punctuation", location=bullet_loc)
        if bullet and ":" in bullet and bullet.index(":") > 40:
            add(results, "WARN", "READABILITY_LEAD", f"Bullet {index} has an overly long lead before the colon", location=bullet_loc)
        first_alpha = next((char for char in bullet if char.isalpha()), "")
        if first_alpha and not first_alpha.isupper():
            add(results, "WARN", "BULLET_CAPITALIZATION", f"Bullet {index} does not start with a capitalized lead", location=bullet_loc)
        if any(
            not (match.group(0).endswith("G") and WIRELESS_G_RE.fullmatch(match.group(0)))
            for match in JOINED_BULLET_UNIT_RE.finditer(bullet)
        ):
            add(results, "WARN", "BULLET_UNIT_SPACING", f"Bullet {index} joins a measurement number and unit", location=bullet_loc)
        if STANDALONE_SINGLE_DIGIT_RE.search(bullet):
            wording = "one through nine" if marketplace == "US" else "eins bis neun"
            add(results, "WARN", "BULLET_NUMBER_STYLE", f"Bullet {index} uses a standalone digit; review {wording} wording", location=bullet_loc)
        prohibited_chars = sorted(set(bullet) & PROHIBITED_BULLET_CHARS)
        if prohibited_chars:
            add(
                results, "FAIL", "BULLET_PROHIBITED_CHAR",
                f"Bullet {index} contains prohibited characters: {''.join(prohibited_chars)}",
                location=bullet_loc,
            )
        for label, pattern in BULLET_PROHIBITED_PATTERNS.get(marketplace, ()):
            if re.search(pattern, bullet, re.IGNORECASE):
                add(results, "FAIL", "BULLET_PROHIBITED_CONTENT", f"Bullet {index} contains prohibited {label}", location=bullet_loc)
        repeated = repeated_content_token(bullet)
        if repeated:
            token, count = repeated
            add(results, "WARN", "READABILITY_REPEAT", f"Bullet {index} repeats content token {token!r} {count} times", location=bullet_loc)
        if re.search(r"\btop\s+rack\b", bullet, re.IGNORECASE) and not re.search(r"\bdishwasher\b", bullet, re.IGNORECASE):
            add(results, "WARN", "READABILITY_CONTEXT", f"Bullet {index} says top rack without dishwasher context", location=bullet_loc)
        if re.search(r"\bober\w*\s+korb\b", bullet, re.IGNORECASE) and not re.search(r"\bspülmaschine\w*\b", bullet, re.IGNORECASE):
            add(results, "WARN", "READABILITY_CONTEXT", f"Bullet {index} mentions an upper rack without dishwasher context", location=bullet_loc)

    if full_listing and len(bullets) == 5:
        ratio, shared = overlap_ratio(bullets[0], bullets[4])
        if ratio >= 0.55 and len(shared) >= 4:
            add(
                results,
                "WARN",
                "READABILITY_DUPLICATE",
                "Bullet 5 substantially repeats Bullet 1; replace it with package, care, constraint, or another new buyer answer",
                location="Bullet 5",
            )

    listing_text = "\n".join(fields.values())
    translation_delivery_parts: list[str] = []
    if isinstance(raw_delivery_translations, dict):
        translation_delivery_parts.extend([
            str(raw_delivery_translations.get("title", "")),
            str(raw_delivery_translations.get("highlights", "")),
        ])
        if full_listing:
            raw_delivery_bullets = raw_delivery_translations.get("bullets", [])
            if isinstance(raw_delivery_bullets, list):
                translation_delivery_parts.extend(str(value) for value in raw_delivery_bullets)
            translation_delivery_parts.append(str(raw_delivery_translations.get("description", "")))
    deliverable_text = "\n".join([listing_text, *translation_delivery_parts])
    for pattern in META_LANGUAGE_PATTERNS:
        if re.search(pattern, listing_text, re.IGNORECASE):
            add(results, "FAIL", "META_LANGUAGE", f"listing contains internal audit wording matching {pattern!r}")
    title_prohibited = sorted(set(title) & PROHIBITED_TITLE_CHARS)
    if title_prohibited:
        add(results, "FAIL", "TITLE_CHAR", f"Title contains prohibited characters: {''.join(title_prohibited)}", location="Title")
    highlights_prohibited = sorted(set(highlights) & PROHIBITED_TITLE_CHARS)
    if highlights_prohibited:
        add(
            results,
            "FAIL",
            "HIGHLIGHTS_CHAR",
            f"Item Highlights contains prohibited characters: {''.join(highlights_prohibited)}",
            location="Product Highlights",
        )
    th_ratio, th_shared = overlap_ratio(title, highlights)
    if th_ratio >= 0.70 and len(th_shared) >= 4:
        add(
            results,
            "WARN",
            "HIGHLIGHTS_DUPLICATE_TITLE",
            "Item Highlights substantially repeats Title wording; use Item Highlights for distinct buyer facts and search terms",
            location="Product Highlights",
        )
    if EMOJI_RE.search(deliverable_text):
        add(results, "FAIL", "EMOJI", "listing fields contain an emoji or symbol from an emoji range")
    if ASIN_RE.search(deliverable_text):
        add(results, "FAIL", "ASIN", "listing fields contain an ASIN-like token")
    if URL_RE.search(deliverable_text):
        add(results, "FAIL", "URL", "listing fields contain a URL")
    if EMAIL_RE.search(deliverable_text):
        add(results, "FAIL", "EMAIL", "listing fields contain an email address")
    for pattern in PROMISE_PATTERNS.get(marketplace, ()):
        if re.search(pattern, listing_text, re.IGNORECASE):
            add(results, "FAIL", "PROMISE_OR_CONTACT", f"listing contains prohibited promise/contact wording matching {pattern!r}")

    title_counts: dict[str, int] = {}
    for token in tokens(title):
        if token not in TITLE_STOP and len(token) >= 2:
            title_counts[token] = title_counts.get(token, 0) + 1
    repeated_title = sorted(token for token, count in title_counts.items() if count > 2)
    if repeated_title:
        add(results, "FAIL", "TITLE_REPETITION", f"Title repeats content words more than twice: {', '.join(repeated_title)}", location="Title")

    bullet_text = "\n".join(bullets)
    keyword_text = (
        "\n".join([title, highlights]) if not full_listing else bullet_text
    )
    keywords = data.get("keywords", [])
    raw_competitors = data.get("competitors", [])
    competitors: list[str] = []
    if not isinstance(raw_competitors, list):
        add(results, "FAIL", "COMPETITOR_SCHEMA", "competitors must be a list")
    else:
        for index, competitor in enumerate(raw_competitors):
            if not isinstance(competitor, str):
                add(
                    results, "FAIL", "COMPETITOR_SCHEMA",
                    f"competitors[{index}] must be a string",
                )
            elif competitor.strip():
                competitors.append(competitor.strip())
    if not isinstance(keywords, list):
        add(results, "FAIL", "KEYWORD_SCHEMA", "keywords must be a list")
    else:
        if not full_listing and len(keywords) > 2:
            add(results, "FAIL", "KEYWORD_SCOPE", "title_highlights accepts at most two locked keywords")
        if competitors and not keywords:
            reason = str(data.get("keyword_audit_reason", "")).strip()
            if reason:
                add(results, "WARN", "KEYWORD_EMPTY", f"competitor data has no keyword audit: {reason}")
            else:
                add(results, "FAIL", "KEYWORD_EMPTY", "competitor data requires a non-empty keyword audit or keyword_audit_reason")
        for item in keywords:
            if not isinstance(item, dict):
                add(results, "FAIL", "KEYWORD_SCHEMA", "keyword entries must be objects")
                continue
            phrase = str(item.get("phrase", "")).strip()
            if not phrase:
                add(results, "FAIL", "KEYWORD_SCHEMA", "keyword phrase is blank")
                continue
            variants = item.get("variants", [])
            if isinstance(variants, str) or not isinstance(variants, list):
                add(results, "FAIL", "KEYWORD_SCHEMA", f"{phrase!r}: variants must be a list")
                continue
            if any(not isinstance(value, str) for value in variants):
                add(results, "FAIL", "KEYWORD_SCHEMA", f"{phrase!r}: variants must contain strings")
                continue
            actual = keyword_count(keyword_text, item)
            reported = item.get("reported_used")
            if reported is not None:
                if type(reported) is not int or reported < 0:
                    add(
                        results, "FAIL", "KEYWORD_SCHEMA",
                        f"{phrase!r}: reported_used must be a non-negative JSON integer",
                    )
                elif actual != reported:
                    add(results, "FAIL", "KEYWORD_REPORTED", f"{phrase!r}: actual {actual}, reported {reported}")
            source = str(item.get("source", "competitor")).strip() or "competitor"
            if not full_listing and source != "user_priority":
                add(
                    results, "FAIL", "KEYWORD_SCOPE",
                    f"{phrase!r}: title_highlights accepts only prefiltered user_priority keywords",
                )
                continue
            eligible_raw = item.get("eligible_locations", [])
            eligible: set[str] = set()
            if eligible_raw:
                if not isinstance(eligible_raw, list):
                    add(results, "FAIL", "KEYWORD_SCHEMA", f"{phrase!r}: eligible_locations must be a list")
                else:
                    for raw_location in eligible_raw:
                        location = resolve_location(str(raw_location))
                        if not location:
                            add(results, "FAIL", "KEYWORD_SCHEMA", f"{phrase!r}: unknown eligible location {raw_location!r}")
                        else:
                            eligible.add(location)
                    # Historical full payloads planned only Bullet positions.
                    placement_fields = fields if all_fields or not full_listing else {
                        k: v for k, v in fields.items() if k.startswith("Bullet ")
                    }
                    for location, field_text in placement_fields.items():
                        if keyword_count(field_text, item) and location not in eligible:
                            add(
                                results, "FAIL", "KEYWORD_PLACEMENT",
                                f"{phrase!r} appears in {display_field(location)}, outside its planned related locations",
                                location=location,
                            )

            # Required locations are an explicit user or workflow constraint.
            # They must be enforced even when eligible_locations is omitted;
            # the latter controls placement restrictions, not activation.
            required_raw = item.get("required_locations", [])
            required: list[str] = []
            if required_raw:
                if not isinstance(required_raw, list) or any(not isinstance(value, str) for value in required_raw):
                    add(results, "FAIL", "KEYWORD_SCHEMA", f"{phrase!r}: required_locations must be a list of strings")
                else:
                    for raw_location in required_raw:
                        location = resolve_location(raw_location)
                        if not location:
                            add(results, "FAIL", "KEYWORD_SCHEMA", f"{phrase!r}: unknown required location {raw_location!r}")
                        else:
                            required.append(location)
                    for location in dict.fromkeys(required):
                        field_text = fields.get(location, "")
                        if not strict_phrase_found(field_text, phrase) and not any(
                            strict_phrase_found(field_text, variant)
                            for variant in item.get("variants", []) if isinstance(variant, str)
                        ):
                            add(
                                results, "FAIL", "KEYWORD_REQUIRED_LOCATION",
                                f"{phrase!r} is missing from required {display_field(location)}",
                                location=location,
                            )
            if source == "user_priority":
                if not full_listing:
                    if not eligible:
                        add(
                            results, "FAIL", "KEYWORD_PRIORITY",
                            f"{phrase!r}: title_highlights requires an explicit Title or Item Highlights location",
                        )
                    elif actual < 1:
                        add(
                            results, "FAIL", "KEYWORD_PRIORITY",
                            f"{phrase!r}: locked keyword is absent from Title and Item Highlights",
                        )
                    elif actual > 2:
                        add(
                            results, "FAIL", "KEYWORD_PRIORITY",
                            f"{phrase!r}: locked keyword appears {actual} times across Title and Item Highlights; maximum is 2",
                        )
                    else:
                        add(
                            results, "PASS", "KEYWORD_PRIORITY",
                            f"{phrase!r}: locked keyword has a valid Title/Item Highlights placement",
                        )
                elif not (all_fields and required):
                    # Explicit traced placements are enforced above, including Description.
                    front_only = eligible and eligible <= {"Title", "Product Highlights"}
                    if actual < 1 and not (front_only and any(keyword_count(fields[k], item) for k in eligible)):
                        add(
                            results, "FAIL", "KEYWORD_PRIORITY",
                            f"{phrase!r}: user priority keyword must appear in a Bullet; "
                            "to omit Bullets, restrict eligible_locations to Title and/or Item Highlights",
                        )
                    else:
                        add(
                            results, "PASS", "KEYWORD_PRIORITY",
                            f"{phrase!r}: user priority keyword has a valid Title, Item Highlights, or Bullet placement",
                        )
            elif "target" in item:
                try:
                    lower, upper = parse_target(item["target"])
                except ValueError as error:
                    add(results, "FAIL", "KEYWORD_TARGET", str(error))
                    continue
                reason = str(item.get("override_reason", "")).strip()
                if not lower <= actual <= upper:
                    if reason and keyword_override_reason_valid(reason):
                        add(
                            results,
                            "WARN",
                            "KEYWORD_OVERRIDE",
                            f"{phrase!r}: actual {actual}, target {lower}-{upper}; override: {reason}",
                        )
                    elif reason:
                        add(
                            results,
                            "FAIL",
                            "KEYWORD_OVERRIDE",
                            f"{phrase!r}: override reason is too vague or uses SEO/ranking justification",
                        )
                    elif actual < lower and actual >= 1:
                        add(
                            results,
                            "WARN",
                            "KEYWORD_BELOW_PREFERRED",
                            f"{phrase!r}: actual {actual} is below competitor median {lower}-{upper}; "
                            "keep natural coverage rather than repeating for legacy keyword density",
                        )
                    elif actual > upper:
                        warning_cap = 6 if len(tokens(phrase)) == 1 else 3
                        if actual <= warning_cap:
                            add(
                                results,
                                "WARN",
                                "KEYWORD_UPPER",
                                f"{phrase!r}: actual {actual} is above target {lower}-{upper} "
                                f"but not above the {warning_cap}-use cap",
                            )
                        else:
                            add(
                                results,
                                "FAIL",
                                "KEYWORD_TARGET",
                                f"{phrase!r}: actual {actual}, target {lower}-{upper} without override reason",
                            )
                    elif actual < lower:
                        add(
                            results,
                            "FAIL",
                            "KEYWORD_TARGET",
                            f"{phrase!r}: actual {actual}, target {lower}-{upper} without override reason",
                        )
            count_scope = "Title/Highlights" if not full_listing else "final-Bullet"
            add(results, "PASS", "KEYWORD_ACTUAL", f"{phrase!r}: actual {count_scope} count {actual}")

    competitor_brands = data.get("competitor_brands", [])
    blocked_terms = data.get("blocked_terms", [])
    if isinstance(blocked_terms, list):
        for item in blocked_terms:
            if isinstance(item, str):
                term, match_mode, reason = item.strip(), "phrase", ""
            elif isinstance(item, dict):
                term = str(item.get("term", "")).strip()
                match_mode = str(item.get("match", "phrase")).strip().lower()
                reason = str(item.get("reason", "")).strip()
            else:
                add(results, "FAIL", "BLOCKED_SCHEMA", "blocked-term entries must be strings or objects")
                continue
            if not term:
                continue
            try:
                found = phrase_found(deliverable_text, term, match_mode)
            except ValueError:
                add(results, "FAIL", "BLOCKED_SCHEMA", f"unsupported blocked-term match mode: {match_mode}")
                continue
            if found:
                if isinstance(competitor_brands, list) and term in competitor_brands:
                    add(results, "FAIL", "BLOCKED_TERM", "[竞争品牌词已排除]")
                else:
                    suffix = f"; {reason}" if reason else ""
                    add(results, "FAIL", "BLOCKED_TERM", f"blocked term {term!r} appears in deliverable copy{suffix}")
    else:
        add(results, "FAIL", "BLOCKED_SCHEMA", "blocked_terms must be a list")

    pending_blocked_terms = data.get("pending_blocked_terms", [])
    if not isinstance(pending_blocked_terms, list):
        add(results, "FAIL", "PENDING_SCHEMA", "pending_blocked_terms must be a list")
    else:
        for item in pending_blocked_terms:
            if not isinstance(item, dict):
                add(results, "FAIL", "PENDING_SCHEMA", "pending blocked entries must be objects")
                continue
            term = str(item.get("term", "")).strip()
            match_mode = str(item.get("match", "phrase")).strip().lower()
            try:
                found = bool(term) and phrase_found(deliverable_text, term, match_mode)
            except ValueError:
                add(results, "FAIL", "PENDING_SCHEMA", f"unsupported pending match mode: {match_mode}")
                continue
            if found:
                add(results, "FAIL", "PENDING_LEAK", f"pending wording {term!r} appears in deliverable copy")

    if not isinstance(competitor_brands, list):
        add(results, "FAIL", "BRAND_SCHEMA", "competitor_brands must be a list")
        competitor_brands = []
    normalized_competitor_brands: list[str] = []
    for index, brand in enumerate(competitor_brands):
        if not isinstance(brand, str):
            add(
                results, "FAIL", "BRAND_SCHEMA",
                f"competitor_brands[{index}] must be a string",
            )
            continue
        value = brand.strip()
        if value:
            normalized_competitor_brands.append(value)
    if competitors and not normalized_competitor_brands:
        reason = str(data.get("competitor_brand_audit_reason", "")).strip()
        if reason:
            add(results, "WARN", "BRAND_EMPTY", f"competitor data has no seller brands: {reason}")
        else:
            add(results, "FAIL", "BRAND_EMPTY", "competitor data requires competitor_brands or competitor_brand_audit_reason")
    brand_re = kwfreq.brand_pattern(normalized_competitor_brands)
    if ((brand_re and brand_re.search(deliverable_text))
            or any(phrase_found(deliverable_text, name, "phrase") for name in normalized_competitor_brands)):
        add(results, "FAIL", "COMPETITOR_BRAND", "Remove the competitor seller brand from deliverable copy")
    if brand_re and isinstance(keywords, list) and any(
            brand_re.search(f) for k in keywords if isinstance(k, dict) for f in keyword_phrases(k)):
        add(results, "FAIL", "BRAND_KEYWORD", "Remove competitor names from keywords and variants")
    for index, lead in brand_leads:
        if kwfreq.brand_pattern([lead]).search(deliverable_text):
            add(results, "FAIL", "BRAND_REVIEW",
                f"Review competitor {index} title opening. Record the full seller name in brand or an empty string for verified generic wording.")

    compatibility_targets_raw = data.get("compatibility_targets", [])
    if not isinstance(compatibility_targets_raw, list):
        add(results, "FAIL", "COMPATIBILITY_SCHEMA", "compatibility_targets must be a list")
        compatibility_targets: list[str] = []
    else:
        compatibility_targets = []
        for index, value in enumerate(compatibility_targets_raw):
            if not isinstance(value, str):
                add(
                    results, "FAIL", "COMPATIBILITY_SCHEMA",
                    f"compatibility_targets[{index}] must be a string",
                )
            elif value.strip():
                compatibility_targets.append(value.strip())
    if marketplace == "US" and re.search(r"\b(?:fit|fits)\s+for\b", listing_text, re.IGNORECASE):
        add(results, "FAIL", "COMPATIBILITY_RELATION", "US compatibility wording must not use fit/fits for")
    for target in compatibility_targets:
        target_pat = _compatibility_target_pattern(target)
        for field_name, field_text in fields.items():
            if re.search(target_pat, field_text.casefold()) and not compatible_target_ok(marketplace, field_text, target):
                allowed = (
                    "compatible with / for / fits"
                    if marketplace == "US"
                    else "kompatibel mit / passend für / für"
                )
                add(results, "FAIL", "COMPATIBILITY_RELATION", f"{display_field(field_name)}: {target!r} is not bound by {allowed}", location=field_name)

    claim_audit = data.get("claim_audit", [])
    allowed_claim_statuses = {"temporary_use", "adjusted_use", "confirmed_use", "omit", "hold"}
    used_claim_statuses = {"temporary_use", "adjusted_use", "confirmed_use"}
    seen_claim_ids: set[str] = set()
    claim_statuses: dict[str, str] = {}
    claim_location_fields: dict[str, set[str]] = {}
    used_mappings_by_field: dict[str, list[str]] = {}
    confirmed_b_by_field: dict[str, list[str]] = {}
    confirmed_b_translation_by_field: dict[str, list[str]] = {}
    confirmed_b_pairs_by_field: dict[str, list[tuple[str, str]]] = {}
    if isinstance(claim_audit, list) and claim_audit:
        for item in claim_audit:
            if not isinstance(item, dict):
                add(results, "FAIL", "CLAIM_SCHEMA", "claim-audit entries must be objects")
                continue
            claim_id = str(item.get("id", "")).strip()
            status = str(item.get("status", "")).strip()
            phrase = str(item.get("phrase", "")).strip()
            match_mode = str(item.get("match", "phrase")).strip().lower()
            if not re.fullmatch(r"[AB]\d+", claim_id):
                add(results, "FAIL", "CLAIM_SCHEMA", f"invalid claim id: {claim_id!r}")
                continue
            if claim_id in seen_claim_ids:
                add(results, "FAIL", "CLAIM_SCHEMA", f"duplicate claim id: {claim_id}")
                continue
            seen_claim_ids.add(claim_id)
            claim_statuses[claim_id] = status
            if status not in allowed_claim_statuses:
                add(results, "FAIL", "CLAIM_SCHEMA", f"{claim_id}: unsupported status {status!r}")
                continue
            if not phrase:
                add(results, "FAIL", "CLAIM_SCHEMA", f"{claim_id}: phrase is blank")
                continue
            locations = item.get("locations", {})
            try:
                found = (
                    bool(locations)
                    if status in used_claim_statuses and isinstance(locations, dict)
                    else phrase_found(listing_text, phrase, match_mode)
                )
            except ValueError:
                add(results, "FAIL", "CLAIM_SCHEMA", f"{claim_id}: unsupported match mode {match_mode!r}")
                continue
            if status in used_claim_statuses and not found:
                add(results, "FAIL", "CLAIM_REQUIRED", f"{claim_id}: used claim {phrase!r} is absent from listing")
            elif status not in used_claim_statuses and found:
                add(results, "FAIL", "CLAIM_HELD", f"{claim_id}: held or omitted claim {phrase!r} leaked into listing")
            else:
                add(results, "PASS", "CLAIM_AUDIT", f"{claim_id}: {status} matches final listing")
            if status in used_claim_statuses:
                if not isinstance(locations, dict) or not locations:
                    add(results, "FAIL", "CLAIM_LOCATION", f"{claim_id}: used claim requires non-empty location matches")
                    continue
                normalized_source_locations: dict[str, str] = {}
                for raw_location, raw_text in locations.items():
                    location = resolve_location(str(raw_location))
                    expected = str(raw_text).strip()
                    if not location:
                        add(results, "FAIL", "CLAIM_LOCATION", f"{claim_id}: unknown location {raw_location!r}")
                    elif location not in fields:
                        add(
                            results, "FAIL", "CLAIM_LOCATION",
                            f"{claim_id}: location {display_field(location)} is outside scope {scope}",
                        )
                    elif not expected:
                        add(results, "FAIL", "CLAIM_LOCATION", f"{claim_id}: blank location match for {raw_location!r}", location=location, claim_id=claim_id)
                    elif not phrase_found(fields[location], expected, "phrase"):
                        add(results, "FAIL", "CLAIM_LOCATION", f"{claim_id}: {expected!r} is absent from {display_field(location)}", location=location, claim_id=claim_id)
                    else:
                        claim_location_fields.setdefault(claim_id, set()).add(location)
                        normalized_source_locations[location] = expected
                translation_locations = item.get("translation_locations", {})
                normalized_translation_locations: dict[str, str] = {}
                if not isinstance(translation_locations, dict) or not translation_locations:
                    add(
                        results, "FAIL", "CLAIM_TRANSLATION_LOCATION",
                        f"{claim_id}: used claim requires non-empty translation location matches",
                    )
                else:
                    for raw_location, raw_text in translation_locations.items():
                        location = resolve_location(str(raw_location))
                        expected = str(raw_text).strip()
                        if not location or location not in fields:
                            add(
                                results, "FAIL", "CLAIM_TRANSLATION_LOCATION",
                                f"{claim_id}: invalid translated location {raw_location!r}",
                            )
                        elif not expected:
                            add(
                                results, "FAIL", "CLAIM_TRANSLATION_LOCATION",
                                f"{claim_id}: blank translated match for {raw_location!r}",
                                location=location, claim_id=claim_id,
                            )
                        elif not phrase_found(
                            translated_fields_for_claims.get(location, ""),
                            expected,
                            "phrase",
                        ):
                            add(
                                results, "FAIL", "CLAIM_TRANSLATION_LOCATION",
                                f"{claim_id}: {expected!r} is absent from translated {display_field(location)}",
                                location=location, claim_id=claim_id,
                            )
                        else:
                            normalized_translation_locations[location] = expected
                if set(normalized_translation_locations) != claim_location_fields.get(claim_id, set()):
                    add(
                        results, "FAIL", "CLAIM_TRANSLATION_COVERAGE",
                        f"{claim_id}: source and translation claim locations differ",
                        claim_id=claim_id,
                    )
                for location, source_text in normalized_source_locations.items():
                    if location in normalized_translation_locations:
                        used_mappings_by_field.setdefault(location, []).append(source_text)
                if claim_id.startswith("B") and status == "confirmed_use":
                    for location, source_text in normalized_source_locations.items():
                        confirmed_b_by_field.setdefault(location, []).append(source_text)
                    for location, translated_text in normalized_translation_locations.items():
                        confirmed_b_translation_by_field.setdefault(location, []).append(
                            translated_text
                        )
                        if location in normalized_source_locations:
                            confirmed_b_pairs_by_field.setdefault(location, []).append((
                                normalized_source_locations[location], translated_text,
                            ))
    else:
        add(results, "FAIL", "CLAIM_SCHEMA", "claim_audit must be a non-empty list")

    nonrecoverable_pattern_set = {
        pattern for _label, pattern in NONRECOVERABLE_PATTERNS.get(marketplace, ())
    }
    for field_name, field_text, translation in [
        *((name, text, False) for name, text in fields.items()),
        *((name, text, True) for name, text in translated_fields_for_claims.items()),
    ]:
        scan_text = re.sub(r"[\u3400-\u9fff]", ",", field_text) if translation else field_text
        for match in PHONE_RE.finditer(scan_text):
            matched_phone = match.group(0)
            if translation and "".join(matched_phone.split()) in "".join(fields.get(field_name, "").split()):
                # The source check already handles the same numeric model, dimension or contact.
                continue
            is_date = bool(ISO_DATE_RE.fullmatch(matched_phone))
            is_unit_spec = _is_unit_spec_not_phone(field_text, match)
            if (
                sum(char.isdigit() for char in matched_phone) >= 7
                and not is_date
                and not is_unit_spec
                and not _mapped_numeric_model(
                    field_text, match, used_mappings_by_field.get(field_name, []),
                )
            ):
                add(
                    results, "FAIL", "PHONE",
                    f"listing fields contain a phone-like number: {matched_phone!r}",
                    location=field_name,
                )
    for field_name, field_text in fields.items():
        field_label = display_field(field_name)
        for label, pattern in NONRECOVERABLE_PATTERNS.get(marketplace, ()):
            if re.search(pattern, field_text, re.IGNORECASE):
                add(
                    results,
                    "FAIL",
                    "NONRECOVERABLE_CLAIM",
                    f"{field_label} contains independently prohibited wording: {label}",
                    location=field_name,
                )
        marketing_text = strip_non_commercial_disclaimer(field_text)
        for pattern in UNSUPPORTED_MARKETING_PATTERNS:
            if pattern in nonrecoverable_pattern_set:
                continue
            if re.search(pattern, marketing_text, re.IGNORECASE):
                add(
                    results,
                    "FAIL",
                    "UNSUPPORTED_MARKETING_CLAIM",
                    f"{field_label} contains unsupported marketing wording matching {pattern!r}",
                    location=field_name,
                )

        confirmed_for_field = confirmed_b_by_field.get(field_name, [])
        filter_pattern_strings = {pattern for _label, pattern in REGULATED_FILTER_PATTERNS}
        risk_scan_text = strip_negative_risk_disclaimers(field_text)
        filter_checked_spans: list[tuple[int, int]] = []
        for label, pattern in REGULATED_FILTER_PATTERNS:
            matches = list(re.finditer(pattern, risk_scan_text, re.IGNORECASE))
            for risk_match in matches:
                filter_checked_spans.append((risk_match.start(), risk_match.end()))
                if not any(
                    _risk_claim_covered(
                        risk_scan_text, risk_match, text
                    )
                    for text in confirmed_for_field
                ):
                    add(
                        results,
                        "FAIL",
                        "FILTER_CLAIM_CONFIRMATION",
                        f"{field_label} uses {label} wording without a matching confirmed Group B claim in the same field",
                        location=field_name,
                    )
        for label, pattern in REGULATED_DELIVERABLE_PATTERNS:
            if pattern in filter_pattern_strings:
                continue
            matches = list(re.finditer(pattern, risk_scan_text, re.IGNORECASE))
            for risk_match in matches:
                if any(
                    start <= risk_match.start() and risk_match.end() <= end
                    for start, end in filter_checked_spans
                ):
                    continue
                if not any(
                    _risk_claim_covered(
                        risk_scan_text, risk_match, text
                    )
                    for text in confirmed_for_field
                ):
                    add(
                        results,
                        "FAIL",
                        "RISK_CLAIM_CONFIRMATION",
                        f"{field_label} uses unconfirmed {label} wording {risk_match.group(0)!r} without a matching Group B claim in the same field",
                        location=field_name,
                    )

    for field_name, translated_text in translated_fields_for_claims.items():
        field_label = display_field(field_name)
        for label, pattern in NONRECOVERABLE_TRANSLATION_PATTERNS:
            if re.search(pattern, translated_text, re.IGNORECASE):
                add(
                    results,
                    "FAIL",
                    "TRANSLATION_NONRECOVERABLE_CLAIM",
                    f"translated {field_label} contains independently prohibited wording: {label}",
                    location=field_name,
                )
        confirmed_pairs = confirmed_b_pairs_by_field.get(field_name, [])
        for label, source_pattern, translation_pattern in CERTIFICATION_TRANSLATION_RULES:
            matches = list(re.finditer(translation_pattern, translated_text, re.IGNORECASE))
            if not matches:
                continue
            confirmed_translations = [
                translation for source, translation in confirmed_pairs
                if re.search(source_pattern, source, re.IGNORECASE)
            ]
            for risk_match in matches:
                if not any(
                    _risk_claim_covered(translated_text, risk_match, translation)
                    for translation in confirmed_translations
                ):
                    add(
                        results, "FAIL", "TRANSLATION_RISK_CLAIM_CONFIRMATION",
                        f"translated {field_label} uses {label} without a matching confirmed source claim in the same field",
                        location=field_name,
                    )
        confirmed_for_field = confirmed_b_translation_by_field.get(field_name, [])
        zh_risk_scan_text = strip_zh_negative_risk_disclaimers(translated_text)
        for label, pattern in HIGH_RISK_TRANSLATION_PATTERNS:
            matches = list(re.finditer(pattern, zh_risk_scan_text, re.IGNORECASE))
            for risk_match in matches:
                if not any(
                    _risk_claim_covered(
                        zh_risk_scan_text, risk_match, text
                    )
                    for text in confirmed_for_field
                ):
                    add(
                        results,
                        "FAIL",
                        "TRANSLATION_RISK_CLAIM_CONFIRMATION",
                        f"translated {field_label} uses unconfirmed {label} wording {risk_match.group(0)!r}",
                        location=field_name,
                    )

    field_claim_ids = data.get("field_claim_ids", {})
    required_claim_fields = list(fields)
    normalized_field_ids: dict[str, list[str]] = {}
    if not isinstance(field_claim_ids, dict):
        add(results, "FAIL", "CLAIM_COVERAGE", "field_claim_ids must be an object")
    else:
        for raw_field, raw_ids in field_claim_ids.items():
            location = resolve_location(str(raw_field))
            if not location:
                add(results, "FAIL", "CLAIM_COVERAGE", f"field_claim_ids contains unknown field {raw_field!r}")
                continue
            if location not in fields:
                add(
                    results, "FAIL", "CLAIM_COVERAGE",
                    f"field_claim_ids contains {display_field(location)}, outside scope {scope}",
                )
                continue
            if not isinstance(raw_ids, list):
                add(results, "FAIL", "CLAIM_COVERAGE", f"field_claim_ids.{raw_field} must be a list")
                continue
            normalized_field_ids.setdefault(location, []).extend(str(value).strip() for value in raw_ids if str(value).strip())
        for field_name in required_claim_fields:
            field_label = display_field(field_name)
            ids = normalized_field_ids.get(field_name, [])
            if not ids:
                add(results, "FAIL", "CLAIM_COVERAGE", f"{field_label} has no mapped claim IDs", location=field_name)
            for claim_id in ids:
                if claim_id not in claim_statuses:
                    add(results, "FAIL", "CLAIM_COVERAGE", f"{field_label} references unknown claim ID {claim_id}", location=field_name, claim_id=claim_id)
                elif claim_statuses[claim_id] not in used_claim_statuses:
                    add(results, "FAIL", "CLAIM_COVERAGE", f"{field_label} references non-used claim ID {claim_id}", location=field_name, claim_id=claim_id)
                elif field_name not in claim_location_fields.get(claim_id, set()):
                    add(results, "FAIL", "CLAIM_COVERAGE", f"{field_label} maps {claim_id}, but that claim has no verified match in the field", location=field_name, claim_id=claim_id)
        mapped_ids = {claim_id for ids in normalized_field_ids.values() for claim_id in ids}
        for claim_id, status in claim_statuses.items():
            if status in used_claim_statuses and claim_id not in mapped_ids:
                add(results, "FAIL", "CLAIM_COVERAGE", f"used claim {claim_id} is not mapped to any final field")
        for claim_id, locations in claim_location_fields.items():
            for location in locations:
                if claim_id not in normalized_field_ids.get(location, []):
                    add(results, "FAIL", "CLAIM_COVERAGE", f"{claim_id} has a verified {display_field(location)} match but is missing from that field's claim map", location=location, claim_id=claim_id)
        bullet_one_ids = set(normalized_field_ids.get("Bullet 1", []))
        bullet_five_ids = set(normalized_field_ids.get("Bullet 5", []))
        if full_listing and len(bullet_five_ids) >= 2 and bullet_five_ids <= bullet_one_ids:
            add(
                results,
                "WARN",
                "READABILITY_DUPLICATE_CLAIMS",
                "Bullet 5 is supported only by claims already used in Bullet 1; add a distinct buyer answer or keep the limited-data wording concise",
                location="Bullet 5",
            )

    if marketplace == "DE":
        if full_listing:
            if re.search(r"\bwarm\s+tips\b", description, re.IGNORECASE):
                add(results, "FAIL", "LOCALIZED_HEADING", "DE Description uses the English heading 'Warm Tips'", location="Description")
            if not DE_HINWEISE_HEADING_RE.search(description):
                add(results, "FAIL", "LOCALIZED_HEADING", "DE Description lacks a localized Hinweise heading", location="Description")
        required_tips = (DE_TIP_1, DE_TIP_2)
        polarity_risks = ("nicht drucklos",)
    else:
        required_tips = (US_TIP_1, US_TIP_2)
        polarity_risks = ("not non-pressurized",)
    for risk in polarity_risks:
        if risk.casefold() in listing_text.casefold():
            add(results, "FAIL", "POLARITY_RISK", f"review likely polarity reversal: {risk!r}")
    if full_listing:
        if not all(tip in description for tip in required_tips):
            add(results, "FAIL", "WARM_TIPS", "Description does not contain both fixed marketplace Warm Tips exactly", location="Description")
        elif not description.endswith(required_tips[1]):
            add(results, "FAIL", "WARM_TIPS_END", "Description does not end with the second fixed Warm Tip", location="Description")
        else:
            add(results, "PASS", "WARM_TIPS", "Description ends with both fixed marketplace Warm Tips")

    translations = data.get("translations", {})
    if not isinstance(translations, dict):
        add(results, "FAIL", "TRANSLATION_SCHEMA", "translations must be an object")
        translations = {}
    translated_title = validated_text(results, translations, "title", "translated Title")
    translated_highlights = validated_text(
        results, translations, "highlights", "translated Item Highlights"
    )
    translated_description = validated_text(
        results, translations, "description", "translated Description"
    )
    raw_translated_bullets = translations.get("bullets", [])
    if full_listing and (not isinstance(raw_translated_bullets, list) or len(raw_translated_bullets) != 5):
        add(results, "FAIL", "TRANSLATION_SCHEMA", "translations.bullets must contain exactly five strings")
        translated_bullets = ["", "", "", "", ""]
    elif not full_listing:
        translated_bullets = []
        if raw_translated_bullets:
            add(results, "FAIL", "SCOPE_FIELD", "title_highlights translations must omit Bullets")
        if translated_description:
            add(results, "FAIL", "SCOPE_FIELD", "title_highlights translations must omit Description")
    else:
        translated_bullets = []
        for index, value in enumerate(raw_translated_bullets, start=1):
            if not isinstance(value, str):
                add(
                    results, "FAIL", "TRANSLATION_SCHEMA",
                    f"translated Bullet {index} must be a string",
                )
                translated_bullets.append("")
            else:
                translated_bullets.append(value.strip())
    translation_consistency(results, "Title", title, translated_title, compatibility_targets, marketplace)
    translation_consistency(results, "Product Highlights", highlights, translated_highlights, compatibility_targets, marketplace)
    if full_listing:
        for index, (source, translated) in enumerate(zip(bullets, translated_bullets), start=1):
            translation_consistency(results, f"Bullet {index}", source, translated, compatibility_targets, marketplace)
        translation_consistency(results, "Description", description, translated_description, compatibility_targets, marketplace)

    translated_listing = "\n".join(
        [translated_title, translated_highlights]
        if not full_listing else
        [translated_title, translated_highlights, *translated_bullets, translated_description]
    )
    validate_package_components(
        results,
        data,
        fields,
        translated_field_values(translations, full_listing),
    )

    translation_terms = data.get("translation_terms", [])
    if not isinstance(translation_terms, list):
        add(results, "FAIL", "TRANSLATION_SCHEMA", "translation_terms must be a list")
    else:
        for item in translation_terms:
            if not isinstance(item, dict):
                add(results, "FAIL", "TRANSLATION_SCHEMA", "translation_terms entries must be objects")
                continue
            source_term = str(item.get("source", "")).strip()
            target_term = str(item.get("target", "")).strip()
            if not source_term or not target_term:
                add(results, "FAIL", "TRANSLATION_SCHEMA", "translation_terms require source and target")
            else:
                for location, text in fields.items():
                    if phrase_count(text, source_term) and target_term not in translated_fields_for_claims.get(location, ""):
                        add(results, "FAIL", "TRANSLATION_TERM", f"translation is missing mapped term {source_term!r} -> {target_term!r}", location=location)

    raw_exemptions = data.get("copy_exemptions", [])
    exemptions = [str(value) for value in raw_exemptions] if isinstance(raw_exemptions, list) else []
    if copy_sources is None:
        copy_sources = [c.splitlines() for c in competitors]
    for competitor_index, parts in enumerate(copy_sources, start=1):
        candidates = [part for part in parts if len(tokens(part)) >= 8]
        for field_name, field in fields.items():
            length, sequence = max((longest_common_run(field, part, exemptions)
                                    for part in candidates), default=(0, ""))
            if length >= 8:
                add(
                    results,
                    "FAIL",
                    "ANTI_COPY",
                    f"{display_field(field_name)} and competitor {competitor_index} share {length} consecutive tokens: {sequence!r}",
                    location=field_name,
                )

    if not any(result.level == "FAIL" for result in results):
        add(results, "PASS", "FINAL", "automated checks passed. Verify source meaning, component scope and translations before publishing.")
    return results


def read_input(path: str | None) -> dict[str, object]:
    if path:
        raw = Path(path).read_text(encoding="utf-8-sig")
    else:
        raw = sys.stdin.read()
        if raw.startswith("\ufeff"):
            raw = raw[1:]
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("top-level JSON value must be an object")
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
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--file", help="read validation JSON from this UTF-8 file instead of stdin")
    args = parser.parse_args()
    try:
        data = read_input(args.file)
        results = validate(data)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"FAIL\tINPUT\t{error}")
        raise SystemExit(1)
    for result in results:
        print(f"{result.level}\t{result.code}\t{result.message}")
    raise SystemExit(1 if any(result.level == "FAIL" for result in results) else 0)


if __name__ == "__main__":
    main()
