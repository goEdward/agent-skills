#!/usr/bin/env python3
"""Deterministic Amazon FBA clearance vs. removal/liquidation calculator.

Designed to be invoked by AI agents or humans so that all unit conversions,
FX conversions, monthly base storage fees, escalating aged inventory surcharges,
and batch totals are computed deterministically without LLM mental arithmetic.
"""

from __future__ import annotations

import argparse
import calendar
import io
import os
import posixpath
import tempfile
import csv
from dataclasses import dataclass
from datetime import date
import json
import math
from pathlib import Path
import re
import sys
from typing import Any, Callable, Optional
from urllib.error import URLError
from urllib.request import urlopen
import xml.etree.ElementTree as ET
import zipfile

M3_TO_FT3 = 35.3146667
IN3_TO_FT3 = 1.0 / 1728.0
KG_TO_LB = 2.20462262
LB_TO_G = 453.59237


@dataclass(frozen=True)
class AgedTier:
    """Single aged-inventory surcharge bracket."""

    min_days: int
    max_days: Optional[int]
    rate_per_unit_vol: float
    min_per_unit: float = 0.0


@dataclass(frozen=True)
class SiteConfig:
    """Fee schedule and defaults for an Amazon marketplace."""

    code: str
    name: str
    currency: str
    symbol: str
    fx_to_cny: float
    vol_unit: str  # "ft3" or "m3"
    base_rates: dict[tuple[str, str], tuple[float, float]]  # (size_tier, category) -> (offpeak, peak)
    aged_tiers: tuple[AgedTier, ...]
    disposal_fn: Callable[[float], float]
    removal_fn: Callable[[float], float]
    liquidation_proc_fn: Optional[Callable[[float], float]]
    special_removal_fn: Optional[Callable[[float], float]] = None
    oversize_removal_fn: Optional[Callable[[float], float]] = None
    oversize_disposal_fn: Optional[Callable[[float], float]] = None
    oversize_liquidation_fn: Optional[Callable[[float], float]] = None
    apparel_exempt_max_days: int = 270


def _us_removal_or_disposal(weight_g: float) -> float:
    """US standard-size removal/disposal fee per unit (2026 rate card, USD)."""
    lb = weight_g / 1000.0 * KG_TO_LB
    if lb <= 0.5:
        return 0.84
    if lb <= 1.0:
        return 1.53
    if lb <= 2.0:
        return 2.27
    extra_lb = math.ceil(lb - 2.0)
    return round(2.89 + 1.06 * extra_lb, 4)


def _us_removal_oversize_or_special(weight_g: float) -> float:
    """US oversize / special-handling (incl. apparel, shoes, jewelry) removal/disposal (USD)."""
    lb = weight_g / 1000.0 * KG_TO_LB
    if lb <= 1.0:
        return 3.12
    if lb <= 2.0:
        return 4.30
    if lb <= 4.0:
        return 6.36
    if lb <= 10.0:
        return 10.04
    extra_lb = math.ceil(lb - 10.0)
    return round(14.32 + 1.06 * extra_lb, 4)


def _us_liquidation_proc(weight_g: float) -> float:
    """US standard-size FBA liquidation processing fee per unit (+15% referral)."""
    lb = weight_g / 1000.0 * KG_TO_LB
    if lb <= 0.5:
        return 0.25
    if lb <= 1.0:
        return 0.30
    if lb <= 2.0:
        return 0.35
    extra_lb = math.ceil(lb - 2.0)
    return round(0.40 + 0.20 * extra_lb, 4)


def _de_disposal(weight_g: float) -> float:
    """DE standard-size disposal fee per unit (2026 rate card, EUR)."""
    if weight_g <= 200:
        return 0.74
    if weight_g <= 500:
        return 1.19
    if weight_g <= 1000:
        return 2.73
    extra_kg = math.ceil((weight_g - 1000.0) / 1000.0)
    return round(3.73 + 1.41 * extra_kg, 4)


def _de_removal_local(weight_g: float) -> float:
    """DE standard-size local return-to-seller fee per unit (2026 rate card, EUR)."""
    if weight_g <= 200:
        return 0.50
    if weight_g <= 500:
        return 0.79
    if weight_g <= 1000:
        return 1.80
    extra_kg = math.ceil((weight_g - 1000.0) / 1000.0)
    return round(2.32 + 0.87 * extra_kg, 4)


def _de_removal_oversize(weight_g: float) -> float:
    """DE oversize local return-to-seller base fee per unit up to 5kg (2026, EUR)."""
    if weight_g <= 500:
        return 2.46
    if weight_g <= 1000:
        return 4.80
    if weight_g <= 2000:
        return 6.15
    if weight_g <= 5000:
        return 8.55
    extra_kg = math.ceil((weight_g - 5000.0) / 1000.0)
    return round(10.49 + 0.86 * extra_kg, 4)


def _eu_oversize_fee(rates: tuple[float, float, float, float, float, float]):
    """Four fixed tiers, then a base charge plus each started kg over 5 kg."""
    def fee(weight_g: float) -> float:
        for maximum, price in zip((500, 1000, 2000, 5000), rates):
            if weight_g <= maximum:
                return price
        return round(rates[4] + rates[5] * math.ceil((weight_g - 5000) / 1000), 4)
    return fee


def _uk_liquidation_proc(weight_g: float) -> float:
    if weight_g <= 200:
        return 0.37
    if weight_g <= 500:
        return 0.49
    if weight_g <= 1000:
        return 0.80
    return round(1.06 + 0.53 * math.ceil((weight_g - 1000) / 1000), 4)


def _de_liquidation_proc(weight_g: float) -> float:
    """DE standard-size FBA liquidation processing fee per unit (+15% referral)."""
    if weight_g <= 200:
        return 0.42
    if weight_g <= 500:
        return 0.52
    if weight_g <= 1000:
        return 0.93
    extra_kg = math.ceil((weight_g - 1000.0) / 1000.0)
    return round(1.02 + 0.53 * extra_kg, 4)


def _uk_disposal(weight_g: float) -> float:
    """UK standard-size disposal fee per unit (2026 rate card, GBP)."""
    if weight_g <= 200:
        return 0.74
    if weight_g <= 500:
        return 1.15
    if weight_g <= 1000:
        return 2.28
    extra_kg = math.ceil((weight_g - 1000.0) / 1000.0)
    return round(2.73 + 0.88 * extra_kg, 4)


def _uk_removal_local(weight_g: float) -> float:
    """UK standard-size local return-to-seller fee per unit (2026 rate card, GBP)."""
    if weight_g <= 200:
        return 0.49
    if weight_g <= 500:
        return 0.71
    if weight_g <= 1000:
        return 1.57
    extra_kg = math.ceil((weight_g - 1000.0) / 1000.0)
    return round(2.03 + 0.80 * extra_kg, 4)


def _uk_removal_oversize(weight_g: float) -> float:
    """UK oversize local return fee per unit (2026 rate card, GBP)."""
    if weight_g <= 500:
        return 2.13
    if weight_g <= 1000:
        return 4.10
    if weight_g <= 2000:
        return 5.27
    if weight_g <= 5000:
        return 7.33
    extra_kg = math.ceil((weight_g - 5000.0) / 1000.0)
    return round(10.49 + 0.80 * extra_kg, 4)


SITES: dict[str, SiteConfig] = {
    "US": SiteConfig(
        code="US",
        name="美国站 (US)",
        currency="USD",
        symbol="$",
        fx_to_cny=6.67,
        vol_unit="ft3",
        base_rates={
            ("standard", "standard"): (0.78, 2.40),
            ("standard", "apparel"): (0.78, 2.40),
            ("standard", "hazmat"): (0.99, 3.63),
            ("oversize", "standard"): (0.56, 1.40),
            ("oversize", "apparel"): (0.56, 1.40),
            ("oversize", "hazmat"): (0.78, 2.43),
        },
        aged_tiers=(
            AgedTier(0, 180, 0.00),
            AgedTier(181, 210, 0.50),
            AgedTier(211, 240, 1.00),
            AgedTier(241, 270, 1.50),
            AgedTier(271, 300, 5.45),
            AgedTier(301, 330, 5.70),
            AgedTier(331, 365, 5.90),
            AgedTier(366, 455, 6.90, min_per_unit=0.30),
            AgedTier(456, None, 7.90, min_per_unit=0.35),
        ),
        disposal_fn=_us_removal_or_disposal,
        removal_fn=_us_removal_or_disposal,
        liquidation_proc_fn=_us_liquidation_proc,
        special_removal_fn=_us_removal_oversize_or_special,
        oversize_removal_fn=_us_removal_oversize_or_special,
        oversize_disposal_fn=_us_removal_oversize_or_special,
    ),
    "DE": SiteConfig(
        code="DE",
        name="德国/欧洲站 (DE/EU)",
        currency="EUR",
        symbol="€",
        fx_to_cny=7.25,
        vol_unit="m3",
        base_rates={
            ("standard", "standard"): (27.54, 52.20),
            ("standard", "apparel"): (19.99, 29.23),
            ("standard", "hazmat"): (30.00, 50.51),
            ("oversize", "standard"): (21.78, 34.49),
            ("oversize", "apparel"): (21.78, 34.49),
            ("oversize", "hazmat"): (27.50, 43.89),
        },
        aged_tiers=(
            AgedTier(0, 240, 0.00),
            AgedTier(241, 270, 47.99),
            AgedTier(271, 300, 125.16),
            AgedTier(301, 330, 129.92),
            AgedTier(331, 365, 135.98),
            AgedTier(366, 455, 227.63, min_per_unit=0.20),
            AgedTier(456, None, 261.97, min_per_unit=0.25),
        ),
        disposal_fn=_de_disposal,
        removal_fn=_de_removal_local,
        liquidation_proc_fn=_de_liquidation_proc,
        oversize_removal_fn=_de_removal_oversize,
        oversize_disposal_fn=_eu_oversize_fee((3.74, 7.67, 10.66, 14.59, 15.23, 1.55)),
        oversize_liquidation_fn=_eu_oversize_fee((0.83, 1.67, 2.51, 4.19, 5.02, 0.52)),
    ),
    "UK": SiteConfig(
        code="UK",
        name="英国站 (UK)",
        currency="GBP",
        symbol="£",
        fx_to_cny=8.68,
        vol_unit="ft3",
        base_rates={
            ("standard", "standard"): (0.76, 1.51),
            ("standard", "apparel"): (0.62, 0.82),
            ("standard", "hazmat"): (0.74, 1.30),
            ("oversize", "standard"): (0.55, 0.87),
            ("oversize", "apparel"): (0.55, 0.87),
            ("oversize", "hazmat"): (0.70, 1.11),
        },
        aged_tiers=(
            AgedTier(0, 240, 0.00),
            AgedTier(241, 270, 1.18),
            AgedTier(271, 300, 3.14),
            AgedTier(301, 330, 3.26),
            AgedTier(331, 365, 3.41),
            AgedTier(366, 455, 5.71, min_per_unit=0.20),
            AgedTier(456, None, 6.14, min_per_unit=0.25),
        ),
        disposal_fn=_uk_disposal,
        removal_fn=_uk_removal_local,
        liquidation_proc_fn=_uk_liquidation_proc,
        oversize_removal_fn=_uk_removal_oversize,
        oversize_disposal_fn=_eu_oversize_fee((3.06, 6.56, 9.68, 12.26, 16.06, 0.88)),
        oversize_liquidation_fn=_eu_oversize_fee((0.85, 1.73, 2.59, 4.32, 5.18, 0.52)),
    ),
}


SITE_ALIASES: dict[str, str] = {
    "us": "US",
    "usa": "US",
    "美国": "US",
    "美国站": "US",
    "美站": "US",
    "de": "DE",
    "eu": "DE",
    "德国": "DE",
    "德国站": "DE",
    "德站": "DE",
    "欧洲": "DE",
    "欧洲站": "DE",
    "uk": "UK",
    "gb": "UK",
    "英国": "UK",
    "英国站": "UK",
    "英站": "UK",
}

SIZE_TIER_ALIASES: dict[str, str] = {
    "standard": "standard",
    "standard-size": "standard",
    "small standard": "standard",
    "small-standard": "standard",
    "small_standard": "standard",
    "large standard": "standard",
    "large-standard": "standard",
    "large_standard": "standard",
    "标准": "standard",
    "标准尺寸": "standard",
    "小号标准": "standard",
    "小号标准尺寸": "standard",
    "大号标准": "standard",
    "大号标准尺寸": "standard",
    "标准大尺寸": "standard",
    "oversize": "oversize",
    "large bulky": "oversize",
    "large-bulky": "oversize",
    "bulky": "oversize",
    "extra-large": "oversize",
    "extra large": "oversize",
    "超大": "oversize",
    "超大件": "oversize",
    "大件": "oversize",
    "超大尺寸": "oversize",
}

CATEGORY_ALIASES: dict[str, str] = {
    "standard": "standard",
    "normal": "standard",
    "general": "standard",
    "non-apparel": "standard",
    "普通": "standard",
    "普货": "standard",
    "常规": "standard",
    "非服装": "standard",
    "apparel": "apparel",
    "clothing": "apparel",
    "clothes": "apparel",
    "shoes": "apparel",
    "footwear": "apparel",
    "bags": "apparel",
    "handbags": "apparel",
    "jewelry": "accessory",
    "jewellery": "accessory",
    "watches": "accessory",
    "watch": "accessory",
    "luggage": "accessory",
    "行李箱": "accessory",
    "行李": "accessory",
    "suitcases": "accessory",
    "手袋": "apparel",
    "背包": "apparel",
    "accessory": "accessory",
    "eyewear": "apparel",
    "眼镜": "apparel",
    "backpacks": "apparel",
    "服装": "apparel",
    "服饰": "apparel",
    "衣服": "apparel",
    "鞋": "apparel",
    "鞋靴": "apparel",
    "箱包": "apparel",
    "包": "apparel",
    "珠宝": "accessory",
    "手表": "accessory",
    "hazmat": "hazmat",
    "dangerous": "hazmat",
    "dangerous goods": "hazmat",
    "dangerous_goods": "hazmat",
    "dg": "hazmat",
    "危险品": "hazmat",
    "危险": "hazmat",
    "带电": "hazmat",
    "电池": "hazmat",
    "易燃": "hazmat",
}

UNIT_ALIASES: dict[str, str] = {
    "m3": "m3",
    "m³": "m3",
    "cbm": "m3",
    "立方米": "m3",
    "ft3": "ft3",
    "ft³": "ft3",
    "cuft": "ft3",
    "cu ft": "ft3",
    "立方英尺": "ft3",
}


def normalize_site(raw: str) -> str:
    """Normalize Chinese/English marketplace names to US/DE/UK."""
    key = str(raw).strip().lower()
    if key in SITE_ALIASES:
        return SITE_ALIASES[key]
    raise ValueError(f"Unsupported site: {raw} (supported: US, DE, UK)")


def normalize_size_tier(raw: Optional[str]) -> str:
    """Normalize Chinese/English Amazon size tiers to standard or oversize."""
    if raw is None or not str(raw).strip():
        return "standard"
    key = str(raw).strip().lower()
    if key in SIZE_TIER_ALIASES:
        return SIZE_TIER_ALIASES[key]
    raise ValueError(f"Unsupported size_tier: {raw}")


def normalize_category(raw: Optional[str]) -> str:
    """Normalize Chinese/English product categories to standard, apparel, or hazmat."""
    if raw is None or not str(raw).strip():
        return "standard"
    key = str(raw).strip().lower()
    if key in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[key]
    raise ValueError(f"Unsupported category: {raw}")


def normalize_vol_unit(raw: Optional[str], fallback: str) -> str:
    """Normalize volume unit aliases (m3/m³/立方米, ft3/ft³/立方英尺)."""
    if raw is None or not str(raw).strip():
        return fallback
    key = str(raw).strip().lower()
    if key in UNIT_ALIASES:
        return UNIT_ALIASES[key]
    raise ValueError(f"Unsupported volume unit: {raw}")


def fetch_live_fx_to_cny(currency: str, timeout_sec: float = 3.0) -> Optional[float]:
    """Fetch live currency -> CNY exchange rate via open.er-api.com, or None on error."""
    url = f"https://open.er-api.com/v6/latest/{currency.upper()}"
    try:
        with urlopen(url, timeout=timeout_sec) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if (not isinstance(payload, dict) or payload.get("result") != "success"
                or payload.get("base_code") != currency.upper() or not isinstance(payload.get("rates"), dict)):
            return None
        rate = payload["rates"].get("CNY")
        if type(rate) in (int, float) and math.isfinite(rate) and round(rate, 4) > 0:
            return round(float(rate), 4)
    except (URLError, TimeoutError, ValueError, OSError, OverflowError):
        return None
    return None


def convert_volume(value: float, from_unit: str, to_unit: str) -> float:
    """Convert volume between m3 and ft3."""
    if from_unit == to_unit:
        return value
    if from_unit == "m3" and to_unit == "ft3":
        return value * M3_TO_FT3
    if from_unit == "ft3" and to_unit == "m3":
        return value / M3_TO_FT3
    raise ValueError(f"Unsupported volume conversion: {from_unit} -> {to_unit}")


def parse_volume_input(
    raw: Any, default_unit: str
) -> tuple[float, str, Optional[tuple[float, float, float, str]]]:
    """Parse scalar volume or LxWxH dimensions; return (val, vol_unit, dims_or_none)."""
    if isinstance(raw, (int, float)):
        val = float(raw)
        if not math.isfinite(val) or val <= 0:
            raise ValueError("体积必须大于 0")
        return val, default_unit, None

    text = str(raw).strip().lower().replace("×", "x").replace("*", "x")
    is_inch = text.endswith("in") or text.endswith("inch") or text.endswith("inches")
    if "x" not in text and (is_inch or text.endswith("cm")):
        raise ValueError("单个长度不是体积，请提供完整长宽高或体积数值")
    if is_inch:
        for suffix in ("inches", "inch", "in"):
            if text.endswith(suffix):
                text = text[: -len(suffix)].strip()
                break
    elif text.endswith("cm"):
        text = text[:-2].strip()

    if "x" in text:
        parts = [float(p.strip()) for p in text.split("x")]
        if len(parts) != 3 or any(not math.isfinite(p) or p <= 0 for p in parts):
            raise ValueError("尺寸格式需为 3 个正数，例如 20x15x5 或 10x8x2in")
        prod = parts[0] * parts[1] * parts[2]
        if not math.isfinite(prod):
            raise ValueError("尺寸乘积超出范围")
        if is_inch:
            return prod * IN3_TO_FT3, "ft3", (parts[0], parts[1], parts[2], "in")
        return prod / 1_000_000.0, "m3", (parts[0], parts[1], parts[2], "cm")

    val = float(text)
    if not math.isfinite(val) or val <= 0:
        raise ValueError("体积必须大于 0")
    return val, default_unit, None


def detect_size_tier(
    site_code: str,
    dims: Optional[tuple[float, float, float, str]],
    weight_g: Optional[float] = None,
) -> tuple[str, str]:
    """Classify Amazon size tier deterministically from LxWxH and weight.

    Returns (billing_size_tier ['standard'|'oversize'], detailed_label).
    """
    if dims is None:
        limit = 20 * LB_TO_G if site_code == "US" else 11900
        if weight_g is not None and weight_g > limit:
            return "oversize", "大件 (重量超过标准尺寸上限)"
        return "standard", "标准尺寸 (未提供长宽高，按默认标准尺寸)"

    d1, d2, d3, dim_unit = dims
    if site_code == "US":
        to_in = 1.0 if dim_unit == "in" else (1.0 / 2.54)
        longest, median, shortest = sorted((d1 * to_in, d2 * to_in, d3 * to_in), reverse=True)
        dim_wt_lb = (longest * median * shortest) / 139.0
        actual_lb = (weight_g / LB_TO_G) if (weight_g and weight_g > 0) else 0.0

        if longest <= 15.0 and median <= 12.0 and shortest <= 0.75 and actual_lb <= 1.0:
            return "standard", "小号标准尺寸 (Small Standard)"
        if (
            longest <= 18.0
            and median <= 14.0
            and shortest <= 8.0
            and max(actual_lb, dim_wt_lb) <= 20.0
        ):
            return "standard", "标准大尺寸 (Large Standard)"
        return "oversize", "超大件 / 大件 (Oversize / Bulky)"

    # DE & UK (cm / kg rules)
    to_cm = 1.0 if dim_unit == "cm" else 2.54
    longest, median, shortest = sorted((d1 * to_cm, d2 * to_cm, d3 * to_cm), reverse=True)
    dim_wt_kg = (longest * median * shortest) / 5000.0
    actual_kg = (weight_g / 1000.0) if (weight_g and weight_g > 0) else 0.0

    if longest <= 33.0 and median <= 23.0 and shortest <= 6.0 and actual_kg <= 0.96:
        return "standard", "信封件 (Envelope · 标准费率)"
    if longest <= 35.0 and median <= 25.0 and shortest <= 12.0 and actual_kg <= 3.90:
        return "standard", "小包裹 (Small Parcel · 标准费率)"
    if (
        longest <= 45.0
        and median <= 34.0
        and shortest <= 26.0
        and actual_kg <= 11.90
        and dim_wt_kg <= 7.96
    ):
        return "standard", "标准包裹 / 标准大件 (Standard Parcel · 标准费率)"
    return "oversize", "超大件 (Oversize)"


def get_aged_tier(site: SiteConfig, age_days: int) -> AgedTier:
    """Find the aged inventory surcharge tier for the given inventory age in days."""
    for tier in site.aged_tiers:
        if tier.max_days is None or age_days <= tier.max_days:
            return tier
    return site.aged_tiers[-1]


def is_peak_month(month_1_to_12: int) -> bool:
    """Oct-Dec (10, 11, 12) are Q4 peak storage months on Amazon US/DE/UK."""
    return month_1_to_12 in (10, 11, 12)


def compute_month_fees(
    site: SiteConfig,
    vol_in_site_unit: float,
    age_days: int,
    month_num: int,
    season_override: Optional[str] = None,
    category: str = "standard",
    size_tier: str = "standard",
) -> tuple[float, float, bool, AgedTier]:
    """Return (base_fee, aged_fee, min_unit_triggered, tier) for one month."""
    if season_override not in (None, "peak", "offpeak"):
        raise ValueError("季节应为 peak 或 offpeak")
    if season_override == "peak":
        peak = True
    elif season_override == "offpeak":
        peak = False
    else:
        peak = is_peak_month(month_num)

    offpeak_rate, peak_rate = site.base_rates.get(
        (size_tier.lower(), "standard" if category == "accessory" else category.lower()),
        site.base_rates[("standard", "standard")],
    )
    base_rate = peak_rate if peak else offpeak_rate
    base_fee = vol_in_site_unit * base_rate

    tier = get_aged_tier(site, age_days)
    if category.lower() in ("apparel", "accessory") and age_days <= site.apparel_exempt_max_days:
        return base_fee, 0.0, False, AgedTier(0, site.apparel_exempt_max_days, 0.0)

    vol_aged = vol_in_site_unit * tier.rate_per_unit_vol
    aged_fee = max(vol_aged, tier.min_per_unit)
    min_triggered = tier.min_per_unit > 0 and tier.min_per_unit > vol_aged
    return base_fee, aged_fee, min_triggered, tier


def _integer(value, field, minimum=0):
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        value = int(value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if type(value) is not int or value < minimum:
        raise ValueError(f"{field} 必须是至少为 {minimum} 的整数")
    return value


def _validated_buckets(buckets, qty):
    if not isinstance(buckets, list):
        raise ValueError("库龄桶必须为列表")
    checked = []
    for row in buckets:
        if not isinstance(row, dict):
            raise ValueError("库龄桶应包含 low/high/age/qty")
        b = {k: _integer(row.get(k), k, int(k == "qty")) for k in ("low", "high", "age", "qty")}
        if not b["low"] <= b["age"] <= b["high"] or any(
            b["low"] <= other["high"] and b["high"] >= other["low"] for other in checked
        ):
            raise ValueError("库龄桶重叠或区间错误，请核对")
        checked.append(b)
    if checked and sum(b["qty"] for b in checked) != qty:
        raise ValueError("库龄桶合计与库存不符")
    return checked


def evaluate_clearance(
    site_code: str,
    cost_rmb: float,
    volume_val: float,
    volume_unit: str,
    age_days: Optional[int] = None,
    months: Optional[int] = None,
    start_month: Optional[int] = None,
    season_override: Optional[str] = None,
    fx_override: Optional[float] = None,
    use_live_fx: bool = False,
    weight_g: Optional[float] = None,
    qty: Optional[int] = None,
    daily_sales: Optional[float] = None,
    expected_net_payout: Optional[float] = None,
    sku: Optional[str] = None,
    category: str = "standard",
    size_tier: str = "auto",
    dims: Optional[tuple[float, float, float, str]] = None,
    threshold_usd_equiv: float = 1.0,
    threshold_ratio: float = 0.70,
    fx_cache: Optional[dict[str, tuple[float, str]]] = None,
    age_buckets: Optional[list[dict[str, int]]] = None,
    start_year: Optional[int] = None,
    as_of: Optional[str] = None,
    utilization_rate: Optional[float] = None,
    billed_weight_g: Optional[float] = None,
    exit_date: Optional[str] = None,
) -> dict[str, Any]:
    """Run full clearance vs. removal evaluation and return structured results."""
    code = normalize_site(site_code)
    explicit_age = age_days is not None
    age_days = _integer(age_days, "age_days") if explicit_age else 0
    issues = []
    notes = []
    for name, value in (("utilization_rate", utilization_rate), ("billed_weight_g", billed_weight_g)):
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
            raise ValueError(f"{name} 应为非负有限数值")
    if billed_weight_g == 0 or (billed_weight_g and weight_g and billed_weight_g < weight_g):
        raise ValueError("计费重须大于零且不低于实重")
    if utilization_rate is not None and code != "US":
        raise ValueError("仅支持美国站提供利用率附加费率")
    if qty is not None:
        qty = _integer(qty, "qty", 1)
    if months is not None:
        months = _integer(months, "months", 1)
    if start_month is not None:
        start_month = _integer(start_month, "start_month", 1)
    if weight_g is not None and weight_g <= 0:
        raise ValueError("重量必须为正数")
    if age_buckets is not None:
        age_buckets = _validated_buckets(age_buckets, qty)
        if age_buckets and explicit_age:
            if len(age_buckets) != 1 or not age_buckets[0]["low"] <= age_days <= age_buckets[0]["high"]:
                raise ValueError("明确库龄与库龄桶冲突")
            age_buckets[0].update(low=age_days, high=age_days, age=age_days)
    if not explicit_age and not age_buckets:
        issues.append("NEEDS_AGE_CONFIRMATION")
        notes.append("库龄未知，仅展示假设初始库龄为零的基线")
    for name, value in (("cost_rmb", cost_rmb), ("volume", volume_val), ("weight_g", weight_g),
                        ("threshold_ratio", threshold_ratio), ("threshold_usd_equiv", threshold_usd_equiv),
                        ("qty", qty), ("age_days", age_days), ("months", months)):
        if value is not None and not math.isfinite(value):
            raise ValueError(f"{name} 必须为有限数值")
    if volume_val <= 0 or (dims and any(not math.isfinite(v) or v <= 0 for v in dims[:3])):
        raise ValueError("体积和尺寸应为正有限数值")
    category = normalize_category(category)
    if size_tier is None or str(size_tier).strip().lower() == "auto":
        size_tier, detected_size_label = detect_size_tier(code, dims, weight_g)
        size_tier_source = "auto_from_dims" if dims is not None else (
            "auto_from_weight" if size_tier == "oversize" else "default"
        )
    else:
        size_tier = normalize_size_tier(size_tier)
        detected_size_label = size_tier
        size_tier_source = "explicit"
    volume_unit = normalize_vol_unit(volume_unit, SITES[code].vol_unit)
    if cost_rmb <= 0:
        raise ValueError("cost_rmb 必须大于 0")
    site = SITES[code]
    fx_source = "default"
    fx = site.fx_to_cny
    if start_month is not None and not 1 <= start_month <= 12:
        raise ValueError("起始月份应为 1–12")
    if fx_override is not None and (not math.isfinite(fx_override) or fx_override <= 0):
        raise ValueError("汇率应为正数")
    if fx_override and fx_override > 0:
        fx = float(fx_override)
        fx_source = "override"
    elif use_live_fx:
        if fx_cache is not None and site.currency in fx_cache:
            fx, fx_source = fx_cache[site.currency]
        else:
            live = fetch_live_fx_to_cny(site.currency)
            if live:
                fx = live
                fx_source = "live"
            else:
                fx_source = "default_after_invalid_or_unavailable_quote"
            if fx_cache is not None:
                fx_cache[site.currency] = (fx, fx_source)

    usd_source = "default"
    usd_fx = SITES["US"].fx_to_cny
    if fx_source == "live" and site.currency != "USD":
        if fx_cache is not None and "USD" in fx_cache:
            usd_fx, usd_source = fx_cache["USD"]
        else:
            live_usd = fetch_live_fx_to_cny("USD")
            usd_source = "live" if live_usd else "default"
            if live_usd:
                usd_fx = live_usd
            if fx_cache is not None:
                fx_cache["USD"] = (usd_fx, "live" if live_usd else "default")

    if daily_sales is not None and (not math.isfinite(daily_sales) or daily_sales < 0):
        raise ValueError("日销必须是非负有限数值")
    if expected_net_payout is not None and not math.isfinite(expected_net_payout):
        raise ValueError("净回款必须是有限数值")
    as_of_date = date.fromisoformat(as_of) if isinstance(as_of, str) else None
    if as_of is not None and as_of_date is None:
        raise ValueError("as_of 需为站点当地日期 YYYY-MM-DD")
    if start_year is not None:
        start_year = _integer(start_year, "start_year", 1)
    if as_of_date and (start_month not in (None, as_of_date.month) or start_year not in (None, as_of_date.year)):
        raise ValueError("库龄日期与起始年月冲突")
    whole_months = not as_of_date and (start_month is not None or start_year is not None)
    if not as_of_date:
        today = date.today()
        if start_month is None and start_year is None:
            as_of_date = today
            notes.append("未提供站点当地日期，按本机当天作为库龄起点")
        else:
            # Monthly projections use a snapshot age unless an actual date was provided.
            as_of_date = date(start_year or today.year, start_month or today.month, 15)
            notes.append("未指定 as_of，按起始月 15 日库龄和整月基础费试算")
    cur_month = as_of_date.month
    if as_of_date.year > 9996:
        raise ValueError("起始年份超出范围")
    first_offset = 0 if whole_months else as_of_date.day - 1
    months_source = "explicit"
    last_day = None
    if exit_date is not None:
        if not isinstance(exit_date, str) or not as_of or months is not None:
            raise ValueError("exit_date 需与 as_of 同用，且不与 months 同用")
        last_day = date.fromisoformat(exit_date)
        if last_day < as_of_date:
            raise ValueError("最后在库日不得早于库龄日期")
        months = (last_day.year - as_of_date.year) * 12 + last_day.month - cur_month + 1
        months_source = "exit_date"
    if months is None:
        if qty and qty > 0 and daily_sales and daily_sales > 0:
            horizon = -first_offset
            for months in range(1, 37):
                year_delta, month_index = divmod(cur_month + months - 2, 12)
                horizon += calendar.monthrange(as_of_date.year + year_delta, month_index + 1)[1]
                if daily_sales * horizon >= qty:
                    break
            else:
                raise ValueError("自动预测超过36个月，请指定较短观察期 --months")
            months_source = "estimated_from_sales"
        elif daily_sales == 0:
            # Keep a one-month cost preview without implying sell-through.
            months = 1
            months_source = "zero_sales_preview"
        else:
            months = 1
            months_source = "default"
    months = max(1, int(months))

    if months > 36:
        raise ValueError("单次最多试算36个月，请缩短观察期")
    vol_m3 = convert_volume(volume_val, volume_unit, "m3")
    vol_ft3 = convert_volume(volume_val, volume_unit, "ft3")
    vol_site = vol_ft3 if site.vol_unit == "ft3" else vol_m3

    too_large = vol_ft3 > 18 * 14 * 8 / 1728 if code == "US" else vol_m3 > 45 * 34 * 26 / 1e6
    inferred = "oversize" if too_large else detect_size_tier(code, dims, weight_g)[0]
    if size_tier_source == "explicit" and (dims or inferred == "oversize") and inferred != size_tier:
        issues.append("SIZE_CONFLICT")
        notes.append(f"指定尺寸档 {size_tier} 与推算 {inferred} 冲突，仅按指定档试算，需复核")
    elif size_tier_source == "default" and too_large:
        size_tier, size_tier_source = "oversize", "volume_exceeds_standard"
        detected_size_label = "大件（体积超过标准件上限，需核实三边）"
        notes.append("已按体积排除标准件，请补充实际三边和账单费档")
    if billed_weight_g is not None and not weight_g:
        raise ValueError("计费重不能代替实重，请补充实重")
    weight_basis = "confirmed" if billed_weight_g else "actual" if weight_g else "unknown"
    if code == "US" and weight_g and not billed_weight_g:
        weight_basis = "estimated"
        if not dims:
            if expected_net_payout is not None:
                issues.append("VERIFY_BILLED_WEIGHT")
            notes.append("缺三边，移除和弃置费用仅按实重估算，核实计费重后再比较")
        else:
            scale = 1 if dims[3] == "in" else 1 / 2.54
            longest, middle, shortest = sorted((d * scale for d in dims[:3]), reverse=True)
            if size_tier == "oversize":
                middle, shortest = max(middle, 2), max(shortest, 2)
            dim_lb = longest * middle * shortest / 139
            if size_tier == "oversize" or weight_g > LB_TO_G:
                billed_weight_g = math.ceil(max(weight_g / LB_TO_G, dim_lb)) * LB_TO_G
                notes.append("计费重按尺寸与实重估算，特殊重件需另核后台")
            if weight_g > 150 * LB_TO_G:
                issues.append("VERIFY_BILLED_WEIGHT")
    billed_weight_g = billed_weight_g or weight_g
    if not weight_g and not dims and size_tier_source == "default":
        notes.append("未提供重量和三边，标准件仅为假设")

    cost_local = cost_rmb / fx
    half_cost_local = cost_local * 0.5
    half_cost_rmb = cost_rmb * 0.5

    monthly_breakdown = []
    total_base = 0.0
    total_aged = 0.0

    low_storage = high_storage = 0.0
    end_of_schedule = date(2027, 2 if code == "US" else 4, 1)
    days_held = 0
    total_utilization = 0.0
    for i in range(months):
        m_num = ((cur_month - 1 + i) % 12) + 1
        snapshot = date(as_of_date.year + (cur_month - 1 + i) // 12, m_num, 15)
        in_schedule = date(2026, 1, 1) <= snapshot < end_of_schedule
        if not in_schedule and "VERIFY_FEE_SCHEDULE" not in issues:
            issues.append("VERIFY_FEE_SCHEDULE")
            notes.append("超出已支持期间，仅以 2026 费率作对照，不代表实际应收费")
        age_delta = (snapshot - as_of_date).days
        eff_age = max(0, age_days + age_delta)
        month_days = calendar.monthrange(snapshot.year, m_num)[1]
        held = month_days - first_offset if i == 0 else month_days
        if last_day and i == months - 1:
            held -= month_days - last_day.day
        days_held += held
        include_snapshot = age_delta >= 0 and (not last_day or snapshot <= last_day)
        base_f, aged_f, min_trig, tier = compute_month_fees(
            site,
            vol_site,
            eff_age,
            m_num,
            season_override,
            category=category,
            size_tier=size_tier,
        )
        utilization = 0.0
        if code == "US" and in_schedule:
            if utilization_rate is None and "VERIFY_UTILIZATION" not in issues:
                issues.append("VERIFY_UTILIZATION")
                notes.append("未核实利用率附加费，以下不含该费用。请按后台费率输入，确定豁免时填 0")
            utilization = (utilization_rate or 0) * vol_site * held / month_days
        total_utilization += utilization
        base_f *= held / month_days
        if not include_snapshot:
            aged_f, min_trig = 0.0, False
        bucket_fees = []
        if age_buckets:
            aged_f = 0.0
            min_trig = False
            for bucket in age_buckets:

                def fee_at(days):
                    if not include_snapshot:
                        return 0.0, 0.0, False, None
                    return compute_month_fees(
                        site, vol_site, days + age_delta, m_num, season_override, category, size_tier
                    )

                _, fee, minimum, _ = fee_at(bucket["age"])
                units = bucket["qty"]
                aged_f += fee * units / qty
                min_trig |= minimum
                low_storage += (base_f + utilization + fee_at(bucket["low"])[1]) * units
                high_storage += (base_f + utilization + fee_at(bucket["high"])[1]) * units
                bucket_fees.append(
                    {
                        **bucket,
                        "age_days": max(0, bucket["age"] + age_delta),
                        "storage_local": round((base_f + utilization + fee) * units, 6),
                    }
                )
        total_base += base_f
        total_aged += aged_f
        is_pk = (
            season_override == "peak"
            or (season_override is None and is_peak_month(m_num))
        )
        monthly_breakdown.append(
            {
                "month_index": i + 1,
                "calendar_month": m_num,
                "snapshot": snapshot.isoformat(),
                "snapshot_already_passed": age_delta < 0,
                "snapshot_in_window": include_snapshot,
                "in_schedule": in_schedule,
                "days_held": held,
                "utilization_fee": round(utilization, 6) if utilization_rate is not None and in_schedule else None,
                "season": "peak" if is_pk else "offpeak",
                "season_zh": "旺季" if is_pk else "淡季",
                "age_days": eff_age if not age_buckets else None,
                "age_buckets": bucket_fees,
                "tier_range": "按库龄桶数量加权" if age_buckets else (
                    f"{tier.min_days}-{tier.max_days}d"
                    if tier.max_days is not None
                    else f"{tier.min_days}+d"
                ),
                "base_fee": round(base_f, 6),
                "aged_fee": round(aged_f, 6),
                "month_total": round(base_f + aged_f + utilization, 6),
                "min_unit_triggered": min_trig,
            }
        )

    total_storage = total_base + total_aged + total_utilization
    remaining_half_local = half_cost_local - total_storage
    remaining_half_rmb = remaining_half_local * fx
    retention_ratio = (remaining_half_local / half_cost_local) if half_cost_local > 0 else 0.0
    # A single manual CNY quote does not define a cross-currency rate.
    cross = SITES["US"].fx_to_cny / site.fx_to_cny
    if site.currency == "USD":
        cross = 1.0
    elif fx_source == "live" and usd_source == "live":
        cross = usd_fx / fx
    threshold_local = threshold_usd_equiv * cross

    removal_fee, disposal_fee, liq_proc_fee = _exit_fees(site, billed_weight_g, size_tier, category)
    liquidation_status = "VERIFY_ELIGIBILITY"
    if code == "US" and category == "hazmat":
        liquidation_status = "INELIGIBLE_HAZMAT"
    elif liq_proc_fee is None:
        liquidation_status = "VERIFY_FEE_AND_ELIGIBILITY"

    net_after_storage = (
        (expected_net_payout - total_storage) if expected_net_payout is not None else None
    )
    advantage_vs_disposal = (
        (net_after_storage + disposal_fee)
        if (net_after_storage is not None and disposal_fee is not None)
        else None
    )

    if retention_ratio >= threshold_ratio and remaining_half_local >= threshold_local:
        status = "KEEP_CLEARING"
        verdict = "✅ 建议继续站内清库（仓储吞噬比例低，半价基准留存充足）"
    elif remaining_half_local > 0 and retention_ratio >= 0.30:
        status = "BORDERLINE"
        verdict = "⚠️ 临界观察区：建议加大降价/Coupon力度在1~2个月内出清；避免拖过271/366天跳档"
    else:
        status = "STOP_OR_FLASH_CLEAR"
        verdict = "❌ 不建议慢清：仓储/超龄费已吞噬过半基准价值，建议立刻骨折秒清或在15日前移除/清货"

    if advantage_vs_disposal is not None:
        if advantage_vs_disposal <= 0:
            status = "STOP_OR_FLASH_CLEAR"
            verdict = "❌ 站内清预计回款扣除仓储后不如直接弃置，建议立即移除/弃置或再提价/砍广告"
        elif status == "STOP_OR_FLASH_CLEAR" and advantage_vs_disposal > 0:
            verdict = (
                "⚠️ 仓储占比高但站内净回款仍优于直接弃置：建议设定截止日期快速秒清，勿拖延"
            )

    if months_source == "zero_sales_preview":
        status = "NEEDS_HORIZON"
        verdict = "日销为零，无法估算清完时间。仅列首月费用，请指定观察期后比较方案。"
    elif daily_sales == 0:
        verdict = f"零销量下的 {months} 个月观察情景，未预测清完时间。" + verdict

    batch_totals = None
    if qty and qty > 0:
        batch_totals = {
            "qty": qty,
            "total_cost_rmb": round(cost_rmb * qty, 2),
            "total_cost_local": round(cost_local * qty, 2),
            "total_half_local": round(half_cost_local * qty, 2),
            "total_storage_local": round(total_storage * qty, 2),
            "total_storage_rmb": round(total_storage * qty * fx, 2),
            "total_remaining_half_local": round(remaining_half_local * qty, 2),
            "total_remaining_half_rmb": round(remaining_half_rmb * qty, 2),
            "total_disposal_local": round(disposal_fee * qty, 2) if disposal_fee is not None else None,
            "total_disposal_rmb": round(disposal_fee * qty * fx, 2) if disposal_fee is not None else None,
            "total_removal_local": round(removal_fee * qty, 2) if removal_fee is not None else None,
            "total_removal_rmb": round(removal_fee * qty * fx, 2) if removal_fee is not None else None,
        }

    if age_buckets:
        batch_totals["storage_range_local"] = [round(low_storage, 2), round(high_storage, 2)]
        if not math.isclose(low_storage, high_storage):
            status = "NEEDS_AGE_CONFIRMATION"
            verdict = "库龄区间跨收费档，请确认各档实际天数后决策。"
    if status in ("NEEDS_HORIZON","NEEDS_AGE_CONFIRMATION") and status not in issues:
        issues.append(status)
    if months_source == "zero_sales_preview" and "NEEDS_HORIZON" not in issues:
        issues.append("NEEDS_HORIZON")
    if net_after_storage is not None and net_after_storage < 0 and disposal_fee is None:
        issues.append("NEEDS_EXIT_FEES")
        notes.append("扣仓储净回款为负，缺少计费重量，不能与退出费用比较")
    remaining_units = None
    if qty is not None and daily_sales is not None:
        remaining_units = max(0, qty - math.floor(min(qty, daily_sales * days_held)))
    if remaining_units or daily_sales == 0:
        issues.append("UNSOLD_STOCK")
        notes.append("按当前日销无法在观察期内售罄，需比较剩余库存退出成本")
    if issues:
        status = ("NEEDS_HORIZON" if "NEEDS_HORIZON" in issues else
                  "NEEDS_AGE_CONFIRMATION" if "NEEDS_AGE_CONFIRMATION" in issues else
                  "NEEDS_CONFIRMATION")
        verdict = "仅列情景，不作确定建议。请核对 " + ", ".join(issues)
    return {
        "sku": sku,
        "issues": issues,
        "notes": notes,
        "as_of": as_of_date.isoformat(),
        "last_day_in_stock": (last_day or snapshot.replace(day=month_days)).isoformat(),
        "age_basis": "buckets" if age_buckets else "specified" if explicit_age else "unknown",
        "utilization_rate": utilization_rate,
        "total_utilization": round(total_utilization, 6) if utilization_rate is not None else None,
        "weight_basis": weight_basis,
        "billed_weight_g": round(billed_weight_g, 4) if billed_weight_g else None,
        "liquidation_status": liquidation_status,
        "liquidation_referral_pct": None if liquidation_status == "INELIGIBLE_HAZMAT" else 15,
        "remaining_units": remaining_units,
        "required_daily_sales": round(qty / days_held, 5) if qty else None,
        "remaining_disposal_local": round(remaining_units * disposal_fee, 2)
            if remaining_units is not None and disposal_fee is not None else None,
        "category": category,
        "size_tier": size_tier,
        "size_tier_label": detected_size_label,
        "size_tier_source": size_tier_source,
        "site_code": site.code,
        "site_name": site.name,
        "currency": site.currency,
        "symbol": site.symbol,
        "fx_to_cny": round(fx, 4),
        "fx_source": fx_source,
        "cost_rmb": round(cost_rmb, 4),
        "cost_local": round(cost_local, 4),
        "half_cost_local": round(half_cost_local, 4),
        "half_cost_rmb": round(half_cost_rmb, 4),
        "vol_m3": round(vol_m3, 6),
        "vol_ft3": round(vol_ft3, 6),
        "vol_site": round(vol_site, 6),
        "vol_site_unit": site.vol_unit,
        "months": months,
        "months_source": months_source,
        "fee_schedule": "2026",
        "reference_only_months": [m["snapshot"][:7] for m in monthly_breakdown if not m["in_schedule"]],
        "sales_horizon_days": days_held,
        "inventory_basis": "按期初数量全期在库计算，未扣减期间售出量",
        "monthly_breakdown": monthly_breakdown,
        "total_base": round(total_base, 4),
        "total_aged": round(total_aged, 4),
        "total_storage": round(total_storage, 4),
        "total_storage_rmb": round(total_storage * fx, 4),
        "remaining_half_local": round(remaining_half_local, 4),
        "remaining_half_rmb": round(remaining_half_rmb, 4),
        "retention_ratio": round(retention_ratio, 4),
        "retention_pct": round(retention_ratio * 100.0, 2),
        "threshold_local": round(threshold_local, 4),
        "threshold_fx_source": "USD" if site.currency == "USD" else (
            "live" if fx_source == usd_source == "live" else "default_pair"),
        "threshold_ratio": threshold_ratio,
        "weight_g": round(weight_g, 2) if weight_g else None,
        "disposal_fee": disposal_fee,
        "removal_fee": removal_fee,
        "liq_proc_fee": liq_proc_fee,
        "expected_net_payout": expected_net_payout,
        "net_after_storage": round(net_after_storage, 4) if net_after_storage is not None else None,
        "advantage_vs_disposal": (
            round(advantage_vs_disposal, 4) if advantage_vs_disposal is not None else None
        ),
        "batch_totals": batch_totals,
        "status": status,
        "verdict": verdict,
    }


def _exit_fees(site, weight_g, size_tier, category):
    disposal_fee = None
    removal_fee = None
    if weight_g and weight_g > 0:
        if size_tier == "oversize" and site.oversize_removal_fn is not None:
            removal_fee = site.oversize_removal_fn(weight_g)
            disposal_fee = (
                site.oversize_disposal_fn(weight_g)
                if site.oversize_disposal_fn is not None
                else site.disposal_fn(weight_g)
            )
        elif category in ("apparel", "hazmat", "accessory") and site.special_removal_fn is not None:
            disposal_fee = site.special_removal_fn(weight_g)
            removal_fee = site.special_removal_fn(weight_g)
        else:
            disposal_fee = site.disposal_fn(weight_g)
            removal_fee = site.removal_fn(weight_g)
    liquidation = site.liquidation_proc_fn
    if size_tier == "oversize" and site.oversize_liquidation_fn:
        liquidation = site.oversize_liquidation_fn
    liq_proc_fee = liquidation(weight_g) if weight_g and liquidation else None
    if site.code == "US" and (size_tier == "oversize" or category != "standard"):
        # Only the <= 1 lb special-handling band has been confirmed here.
        liq_proc_fee = 0.60 if category != "hazmat" and weight_g and weight_g <= LB_TO_G else None
    return removal_fee, disposal_fee, liq_proc_fee


def _resolve_weights(weights, site_code, dims, size_tier, category):
    """Prefer grams, but never use rounding tolerance to cross a billing boundary."""
    if not weights:
        return None
    if any(not math.isfinite(w) or w <= 0 for w in weights):
        raise ValueError("重量必须为正有限数值")
    if len(weights) == 1:
        return weights[0]

    def charges(weight):
        tier = (detect_size_tier(site_code, dims, weight)[0] if not size_tier or str(size_tier).strip().lower() == "auto"
                else normalize_size_tier(size_tier))
        return tier, _exit_fees(SITES[site_code], weight, tier, normalize_category(category or "standard"))

    low, high = min(weights), max(weights)
    if not math.isclose(low, high, rel_tol=0.001) or charges(low) != charges(high):
        raise ValueError("重量数值或收费档位冲突，请核对单位和精度")
    return weights[0]


def _weight_grams(grams, pounds, site_code, dims, size_tier, category):
    weights = [float(grams)] if grams is not None else []
    if pounds is not None:
        weights.append(float(pounds) * LB_TO_G)
    return _resolve_weights(weights, site_code, dims, size_tier, category)


def _payout(values, row):
    amounts = {float(value) for value in values if value is not None and value != ""}
    if len(amounts) > 1:
        raise ValueError(f"第 {row} 条净回款字段冲突，请核对 expected_net_payout 和 net_payout")
    return next(iter(amounts), None)


def evaluate_batch(items: list[dict[str, Any]], use_live_fx: bool = False) -> dict[str, Any]:
    """Evaluate a list of SKU dicts and aggregate totals by currency and RMB."""
    fx_cache: dict[str, tuple[float, str]] = {}
    results = []
    skipped_zero = []
    seen = set()
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"第 {idx} 条应为对象")
        item = {k:v for k,v in item.items() if not isinstance(v,str) or v.strip()}
        if item.get("qty") is not None and _integer(item["qty"], "库存") == 0:
            if item.get("age_buckets"):
                raise ValueError(f"第 {idx} 条库龄桶与零库存不符")
            skipped_zero.append(idx)
            continue
        if item.get("cost_rmb") is None:
            raise ValueError(f"第 {idx} 条缺少 cost_rmb")
        for key in ("vol", "volume", "cost_rmb", "weight_g", "weight_lb", "fx", "daily_sales",
                    "expected_net_payout", "net_payout"):
            if isinstance(item.get(key), (bool, list, dict)):
                raise ValueError(f"第 {idx} 条 {key} 不接受布尔值或复合类型")
        site_code = normalize_site(str(item.get("site") or item.get("site_code") or "US"))
        if item.get("site_code") and normalize_site(item["site_code"]) != site_code:
            raise ValueError(f"第 {idx} 条站点字段冲突")
        if item.get("sku"):
            identity = tuple(str(item.get(k) or "").strip() for k in
                             ("store","warehouse","sku","fnsku","lot"))
            if (site_code, identity) in seen:
                raise ValueError(f"第 {idx} 条 SKU 重复，不可合并多期快照，请分期试算或核实店铺、仓库与独立批次")
            seen.add((site_code, identity))
        default_unit = normalize_vol_unit(item.get("unit"), SITES[site_code].vol_unit)
        vol_raw = item.get("vol") if item.get("vol") is not None else item.get("volume")
        if vol_raw is None:
            raise ValueError(f"第 {idx} 条缺少 vol/volume 字段")
        vol_val, parsed_unit, dims = parse_volume_input(vol_raw, default_unit)

        if item.get("vol") is not None and item.get("volume") is not None:
            other, unit, alt_dims = parse_volume_input(item["volume"], default_unit)
            if (not math.isclose(vol_val, convert_volume(other, unit, parsed_unit), rel_tol=0.001)
                    or (dims and alt_dims and not compatible_dims(dims, alt_dims))):
                raise ValueError(f"第 {idx} 条体积字段冲突")
            dims = dims or alt_dims
        res = evaluate_clearance(
            start_year=item.get("start_year"),
            as_of=item.get("as_of"), exit_date=item.get("exit_date"),
            utilization_rate=item.get("utilization_rate"),
            billed_weight_g=item.get("billed_weight_g"),
            site_code=site_code,
            cost_rmb=float(item["cost_rmb"]),
            volume_val=vol_val,
            volume_unit=parsed_unit,
            age_days=item.get("age_days"),
            months=item.get("months"),
            start_month=item.get("start_month"),
            season_override=item.get("season"),
            fx_override=float(item["fx"]) if item.get("fx") is not None else None,
            use_live_fx=use_live_fx,
            weight_g=_weight_grams(item.get("weight_g"), item.get("weight_lb"), site_code, dims,
                                   item.get("size_tier"), item.get("category")),
            qty=item.get("qty"),
            daily_sales=float(item["daily_sales"]) if item.get("daily_sales") is not None else None,
            expected_net_payout=_payout((item.get("expected_net_payout"), item.get("net_payout")), idx),
            sku=item.get("sku") or f"SKU-{idx}",
            category=str(item.get("category") or "standard").lower(),
            size_tier=str(item.get("size_tier") or "auto").lower(),
            dims=dims,
            fx_cache=fx_cache,
            age_buckets=item.get("age_buckets"),
        )
        # A report is a snapshot, not evidence that stock remained unchanged.
        observed = str(item.get("report_date") or item.get("period") or "").strip()
        if item.get("report_date") or re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", observed):
            try:
                stamp = date(*map(int, observed.replace("/", "-").split("-")))
            except (TypeError, ValueError):
                raise ValueError(f"第 {idx} 条报表日期需为 YYYY-MM-DD") from None
            if stamp.isoformat() != res["as_of"]:
                raise ValueError(f"第 {idx} 条报表日期 {stamp} 与库龄基准日 {res['as_of']} 不一致，"
                                 "请更新库存报表，或将 as_of 设为报表日期进行历史试算")
        res.update({k: item[k] for k in ("source_line", "sheet", "cost_basis", "store", "warehouse",
                                         "fnsku", "period", "lot", "defaults_used") if k in item})
        if item.get("average_only") and not item.get("qty"):
            res["notes"].append("期间平均在库数量不能用于推算当前库存，请补充当前件数")
            res["issues"].append("MISSING_CURRENT_QTY")
            res.update(status="NEEDS_CONFIRMATION", verdict="缺少当前库存，仅列单件费用")
        results.append(res)

    if skipped_zero and not results:
        raise ValueError("全部为零库存，无可评估商品")
    summary_rmb = {
        "skipped_zero_qty_count": len(skipped_zero),
        "skipped_zero_qty_rows": skipped_zero,
        "count": len(results),
        "needs_age_confirmation": sum("NEEDS_AGE_CONFIRMATION" in r["issues"] for r in results),
        "needs_horizon": sum("NEEDS_HORIZON" in r["issues"] for r in results),
        "keep_clearing": sum(1 for r in results if r["status"] == "KEEP_CLEARING"),
        "borderline": sum(1 for r in results if r["status"] == "BORDERLINE"),
        "stop_or_flash": sum(1 for r in results if r["status"] == "STOP_OR_FLASH_CLEAR"),
    }
    if all(r["batch_totals"] is not None for r in results):
        summary_rmb["total_qty"] = sum(r["batch_totals"]["qty"] for r in results)
        summary_rmb["total_cost_rmb"] = round(
            sum(r["batch_totals"]["total_cost_rmb"] for r in results), 2
        )
        summary_rmb["total_storage_rmb"] = round(
            sum(r["batch_totals"]["total_storage_rmb"] for r in results), 2
        )
        summary_rmb["total_remaining_half_rmb"] = round(
            sum(r["batch_totals"]["total_remaining_half_rmb"] for r in results), 2
        )
    known = [r["batch_totals"] for r in results if r["batch_totals"]]
    summary_rmb["missing_quantity"] = [r["sku"] for r in results if not r["batch_totals"]]
    summary_rmb["known_subtotal"] = {
        name: round(sum(entry[name] for entry in known), 2)
        for name in ("qty", "total_cost_rmb", "total_storage_rmb")
    }
    summary_rmb["needs_confirmation"] = sum(bool(r["issues"]) for r in results)
    return {"items": results, "summary": summary_rmb}


def compatible_dims(a, b):
    def cm(dims):
        return sorted(n * (2.54 if dims[3] == "in" else 1) for n in dims[:3])
    return all(math.isclose(u, v, rel_tol=0.001) for u, v in zip(cm(a), cm(b)))


def _col_letters_to_index(col_ref: str) -> int:
    """Convert Excel column letters (e.g. 'A', 'AA') to 0-based index."""
    idx = 0
    for ch in col_ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return max(0, idx - 1)


class _ExcelNumber(str):
    """Preserve raw identifier spelling and distinguish numeric XML from localized text."""


def _read_xlsx_rows(path: Path, sheet=None, source=None) -> list[tuple[int, list[str]]]:
    """Read an explicitly selected or sole visible worksheet of an .xlsx file using Python stdlib only."""
    with zipfile.ZipFile(path, "r") as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [
                        t.text or ""
                        for t in si.iter()
                        if t.tag.endswith("}t") or t.tag == "t"
                    ]
                    shared_strings.append("".join(parts))

        sheet_names = sorted(
            n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        if "xl/workbook.xml" in zf.namelist():
            book = ET.fromstring(zf.read("xl/workbook.xml"))
            rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            targets = {r.get("Id"): posixpath.normpath(posixpath.join("xl", r.get("Target"))).lstrip("/")
                       for r in rels if r.get("Type","").endswith("/worksheet")
                       and r.get("TargetMode") != "External"}
            visible = {}
            for s in book.findall(".//{*}sheet"):
                rid = next((v for k,v in s.attrib.items() if k.endswith("}id")), None)
                if s.get("state","visible") == "visible" and rid in targets:
                    visible[s.get("name")] = targets[rid]
        else:
            visible = {name:name for name in sheet_names}
        if sheet is None and len(visible) == 1:
            sheet = next(iter(visible))
        if sheet not in visible:
            raise ValueError(f"请用 --sheet 指定有效可见工作表 {list(visible)}")
        if source is not None:
            source["sheet"] = sheet
        ws_root = ET.fromstring(zf.read(visible[sheet]))

        rows: list[tuple[int, list[str]]] = []
        for row_el in ws_root.iter():
            if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                continue
            row_map: dict[int, str] = {}
            max_col = -1
            for cell in row_el:
                if not (cell.tag.endswith("}c") or cell.tag == "c"):
                    continue
                ref = cell.attrib.get("r", "")
                col_idx = _col_letters_to_index(ref) if ref else (max_col + 1)
                max_col = max(max_col, col_idx)
                ctype = cell.attrib.get("t", "")
                if ctype == "e" or cell.find("{*}f") is not None:
                    raise ValueError(f"{sheet} {ref} 公式或错误单元格，请重算并提供粘贴为值的文件")
                if ctype == "s":
                    raw_index = cell.findtext("{*}v") or ""
                    if not raw_index.isdigit() or int(raw_index) >= len(shared_strings):
                        raise ValueError(f"{sheet} {ref} 无效共享字符串索引")
                val = ""
                if ctype == "inlineStr":
                    val = "".join(
                        t.text or ""
                        for t in cell.iter()
                        if t.tag.endswith("}t") or t.tag == "t"
                    )
                else:
                    v_el = next(
                        (ch for ch in cell if ch.tag.endswith("}v") or ch.tag == "v"), None
                    )
                    if v_el is not None and v_el.text is not None:
                        raw_v = v_el.text
                        if ctype == "s" and raw_v.isdigit():
                            s_idx = int(raw_v)
                            val = shared_strings[s_idx]
                        elif ctype == "b":
                            val = "TRUE" if raw_v == "1" else "FALSE"
                        elif ctype in ("", "n"):
                            val = _ExcelNumber(raw_v.strip())
                        else:
                            val = raw_v
                row_map[col_idx] = val if isinstance(val, _ExcelNumber) else val.strip()
            if max_col >= 0:
                line = int(row_el.get("r", len(rows) + 1))
                rows.append((line, [row_map.get(i, "") for i in range(max_col + 1)]))
        return rows


def checked_headers(headers):
    keys = [re.sub(r"[\s\-]+", "_", name.strip().lower()) for name in headers if name.strip()]
    if len(keys) != len(set(keys)) or "__line__" in keys:
        raise ValueError("重复或冲突表头，请核对列名")


def _read_table_dicts(path: Path, sheet=None, source=None, delimiter=None) -> list[dict[str, str]]:
    """Read CSV, TSV, TXT, or XLSX file into a list of normalized header->value dicts."""
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        raw_rows = _read_xlsx_rows(path, sheet, source)
        if not raw_rows:
            return []
        headers = [h.strip() for h in raw_rows[0][1]]
        checked_headers(headers)
        return [
            {"__line__": str(n), **{headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers)) if headers[i]}}
            for n, r in raw_rows[1:]
            if any(cell.strip() for cell in r)
        ]

    raw_bytes = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"无法解码表格文件: {path}")

    if not delimiter:
        possible = []
        for candidate in ("\t",";",","):
            headers = next(csv.reader(io.StringIO(text), delimiter=candidate), [])
            if len(headers) > 1:
                possible.append(candidate)
        if len(possible) != 1:
            raise ValueError("无法唯一确定分隔符，请提供 --delimiter")
        delimiter = possible[0]
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter, strict=True)
    checked_headers(reader.fieldnames or [])
    rows = []
    for row in reader:
        if None in row:
            raise ValueError(f"第 {reader.line_num} 行列数过多，请核对分隔符和小数逗号")
        rows.append(
            {"__line__": str(reader.line_num), **{k.strip(): (v or "").strip() for k, v in row.items()}}
        )
    return rows


def _pick_col(row_norm: dict[str, str], candidates: tuple[str, ...]) -> Optional[str]:
    """Find first non-empty value matching normalized header candidates."""
    values = {c: row_norm[c].strip() for c in candidates if c in row_norm and row_norm[c].strip()}
    if candidates[0] not in ("sku",):
        normalized = {normalize_site(v) if candidates[0] == "site" else v for v in values.values()}
        if len(normalized) > 1:
            raise ValueError(f"别名列冲突 {list(values)}")
    for c in candidates:
        val = row_norm.get(c)
        if val is not None and val.strip() != "":
            return val
    return None


def _parse_float_cell(raw: Optional[str], site: str = "US", currency: str = "",
                      number_format: str = "auto") -> Optional[float]:
    if raw is None or raw.strip() in ("", "-", "--", "N/A"):
        return None
    typed = isinstance(raw, _ExcelNumber)
    german = not typed and (number_format == "de" or (number_format == "auto" and site == "DE"))
    text = raw.strip()
    symbols = {"CNY": ("¥", "￥", "元", "RMB", "CNY"), "USD": ("$", "USD"),
               "EUR": ("€", "EUR"), "GBP": ("£", "GBP")}
    for symbol in symbols.get(currency, ()):
        if text.upper().startswith(symbol):
            text = text[len(symbol):].strip()
            break
        if text.upper().endswith(symbol):
            text = text[:-len(symbol)].strip()
            break
    if re.search(r"[¥￥$€£元]|USD|GBP|EUR|RMB|CNY", text, re.I):
        raise ValueError(f"币种不符，要求 {currency or '无币种'}，收到 {raw!r}")
    if german and re.fullmatch(r"[+-]?[1-9]\d{0,2}(?:\.\d{3})+", text):
        if number_format == "auto" and text.count(".") == 1:
            raise ValueError(f"数字 {raw!r} 可能为小数或千位分隔，请指定 --number-format de 或 decimal-dot")
        text = text.replace(".", "")
    if "," in text:
        if german and re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+),\d+", text):
            text = text.replace(".", "").replace(",", ".")
        elif not german and re.fullmatch(r"[+-]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?", text):
            text = text.replace(",", "")
        else:
            raise ValueError(f"数字格式不明 {raw!r}，请核对站点和小数点")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?", text) or not math.isfinite(
        float(text)
    ):
        raise ValueError(f"无效数字 {raw!r}")
    return float(text)


WEIGHTS = {
    "g": 1,
    "gram": 1,
    "grams": 1,
    "克": 1,
    "kg": 1000,
    "kilogram": 1000,
    "kilograms": 1000,
    "千克": 1000,
    "lb": LB_TO_G,
    "lbs": LB_TO_G,
    "磅": LB_TO_G,
    "pound": LB_TO_G,
    "pounds": LB_TO_G,
    "oz": LB_TO_G / 16,
    "ounce": LB_TO_G / 16,
    "ounces": LB_TO_G / 16,
    "盎司": LB_TO_G / 16,
}
LENGTHS = {
    "cm": 1,
    "厘米": 1,
    "centimeters": 1,
    "centimetres": 1,
    "mm": 0.1,
    "毫米": 0.1,
    "m": 100,
    "米": 100,
    "in": 2.54,
    "inch": 2.54,
    "inches": 2.54,
    "英寸": 2.54,
}
VOLUMES = {
    **{k: (v, 1) for k, v in UNIT_ALIASES.items()},
    "cm3": ("m3", 1e-6),
    "立方厘米": ("m3", 1e-6),
    "mm3": ("m3", 1e-9),
    "in3": ("ft3", IN3_TO_FT3),
    "cubic feet": ("ft3", 1),
    "cubic meters": ("m3", 1),
}


def measurement(text, column, units, number):
    match = re.fullmatch(r"([+\-\d.,]+(?:e[+-]?\d+)?)\s*(.*)", text.lower().strip())
    if not match:
        raise ValueError(f"无法识别 {text!r}")
    value = number(text if isinstance(text, _ExcelNumber) else match[1])
    inline, column = (u.strip().lower().replace("³", "3").replace("^3", "3") for u in (match[2], column))
    if (inline or column) not in units or (inline and column and units[inline] != units.get(column)):
        raise ValueError(f"单位缺失、冲突或未知 {text!r} / {column!r}")
    if value is None or value <= 0:
        raise ValueError(f"尺寸、重量或体积须为正数 {text!r}")
    return value, units[inline or column]


def table_buckets(norm, number):
    result = []
    typical = {456: 460, 366: 370, 271: 275, 181: 200, 91: 120}
    for key, raw in norm.items():
        if not key.startswith("inv_age_") or not raw:
            continue
        count = number(raw)
        if not count:
            continue
        m = re.fullmatch(r"inv_age_(\d+)_(?:(?:to_)?(\d+)|plus)_days", key)
        if not m or not count.is_integer() or count < 0:
            raise ValueError(f"请确认库龄数量 {key}={raw}")
        lo = int(m[1])
        hi = int(m[2]) if m[2] else max(1000, lo)
        if hi < lo or any(lo <= b["high"] and hi >= b["low"] for b in result):
            raise ValueError("库龄桶重叠或区间错误，请核对")
        result.append(dict(low=lo, high=hi, age=min(hi, typical.get(lo, lo)), qty=int(count)))
    return result


def table_to_batch_items(
    path: Path,
    default_site: str = "US",
    default_age_days: Optional[int] = None,
    default_months: Optional[int] = None,
    skipped: Optional[list[int]] = None,
    default_unit: Optional[str] = None,
    number_format: str = "auto",
    weight_number_format: Optional[str] = None,
    skipped_zero: Optional[list[int]] = None,
    default_size_tier: str = "auto",
    default_category: str = "standard",
    sheet=None,
    delimiter=None,
    cost_basis=None,
    cost_number_format=None,
    excluded=None,
) -> list[dict[str, Any]]:
    """Convert Amazon Seller Central CSV/TSV/XLSX (with cost column) to batch items."""
    source = {}
    raw_rows = _read_table_dicts(path, sheet, source, delimiter)
    if excluded is None:
        excluded = []
    if skipped_zero is None:
        skipped_zero = []
    items: list[dict[str, Any]] = []

    for idx, row in enumerate(raw_rows, start=2):
        norm = {re.sub(r"[\s\-]+", "_", k.strip().lower()): v for k, v in row.items() if k}

        idx = int(row.get("__line__", idx))
        try:
            site_raw = _pick_col(
                norm, ("site", "site_code", "country", "country_code", "marketplace", "站点", "国家")
            )
            site_code = normalize_site(site_raw) if site_raw else normalize_site(default_site)

            def number(raw, currency=""):
                return _parse_float_cell(raw, site_code, currency, number_format)

            sku = _pick_col(norm, ("sku", "seller_sku", "merchant_sku", "fnsku", "asin", "product_name", "品名")) or f"ROW-{idx}"
            origin = dict(sku=sku, source_line=idx, site_code=site_code, **source)
            qty_val = number(
                _pick_col(
                    norm,
                    (
                        "qty",
                        "quantity",
                        "available",
                        "afn_fulfillable_quantity",
                        "库存",
                        "数量",
                    ),
                )
            )
            if qty_val is not None:
                qty_val = _integer(qty_val, "库存")
                if qty_val == 0:
                    if table_buckets(norm, number):
                        raise ValueError("库龄桶与零库存不符")
                    skipped_zero.append(idx)
                    excluded.append(dict(origin,status="ZERO_QTY"))
                    continue

            ambiguous = _pick_col(norm, ("总成本","商品总成本"))
            unit_cost = _pick_col(norm, ("cost_rmb","cost","成本","采购成本","头程+采购",
                                        "cost(rmb)","成本(rmb)","成本(元)"))
            if ambiguous and (unit_cost or cost_basis not in ("unit","batch")):
                raise ValueError("总成本需单独选择 --cost-basis unit 或 batch，不能与单价列混用")
            source_cost = ambiguous or unit_cost
            fmt = cost_number_format or number_format
            if (site_code == "DE" and fmt == "auto" and source_cost and not isinstance(source_cost, _ExcelNumber)
                    and re.search(r"\d+,\d{3}(?!\d)",source_cost)):
                raise ValueError("成本数字存在歧义，请指定 --cost-number-format")
            cost_val = _parse_float_cell(source_cost, site_code, "CNY", fmt)
            if ambiguous and cost_basis == "batch" and cost_val is not None:
                if not qty_val:
                    raise ValueError("整批成本需当前库存件数")
                cost_val /= qty_val
            if cost_val is None or cost_val <= 0:
                if skipped is not None:
                    skipped.append(idx)
                excluded.append(dict(origin,status="MISSING_COST"))
                continue

            sides = [
                _pick_col(norm, keys)
                for keys in (
                    ("longest_side", "length", "长"),
                    ("median_side", "width", "宽"),
                    ("shortest_side", "height", "高"),
                )
            ]
            dim = _pick_col(norm, ("measurement_units", "dimension_unit", "unit_of_dimension", "尺寸单位"))
            unit = _pick_col(norm, ("volume_units", "volume_unit", "unit", "体积单位"))
            raw = _pick_col(norm, ("vol", "volume", "item_volume", "体积", "尺寸", "长宽高"))
            separate_sides = any(sides)
            if not separate_sides and raw and re.search(r"[x×*]", raw.lower()):
                sides = re.split(r"[x×*]", raw.lower())
                suffix = re.search(r"([a-z一-龥]+)$", sides[-1])
                dim = dim or unit or (suffix[1] if suffix else "cm")
            if any(sides):
                if len(sides) != 3 or not all(sides):
                    raise ValueError("请提供完整长宽高")
                lengths = [measurement(v, dim or unit or "", LENGTHS, number) for v in sides]
                vol_field = "x".join(str(n * factor) for n, factor in lengths) + "cm"
                unit_field = "m3"
                if separate_sides and raw:
                    measured, _, measured_dims = parse_volume_input(vol_field, unit_field)
                    if re.search(r"[x×*]", raw.lower()):
                        value, actual_unit, other_dims = parse_volume_input(raw, unit_field)
                        if not compatible_dims(measured_dims, other_dims):
                            raise ValueError("两组三边尺寸冲突")
                    else:
                        fallback = "" if re.search(r"[^0-9.,+\-eE]", raw.strip()) else default_unit or SITES[site_code].vol_unit
                        value, (actual_unit, factor) = measurement(raw, unit or fallback, VOLUMES, number)
                        value *= factor
                    if not math.isclose(measured,convert_volume(value, actual_unit,"m3"),rel_tol=.01):
                        raise ValueError("体积与三边尺寸冲突")
            elif raw:
                inline = re.search(r"[^0-9.,+\-eE]", raw.strip())
                fallback = "" if inline else (default_unit or SITES[site_code].vol_unit)
                val, (unit_field, factor) = measurement(raw, unit or fallback, VOLUMES, number)
                vol_field = val * factor
            else:
                raise ValueError("缺少体积或长宽高列")

            age_val = number(_pick_col(norm, ("age_days", "age", "库龄", "库龄天数")))
            buckets = table_buckets(norm, number)
            bucket_age = bool(buckets and age_val is None and default_age_days is None)
            if age_val is None:
                age_val = default_age_days
            if age_val is not None and (age_val < 0 or int(age_val) != age_val):
                raise ValueError("库龄应为非负整数")
            if buckets:
                if age_val is not None:
                    if len(buckets) != 1 or not buckets[0]["low"] <= age_val <= buckets[0]["high"]:
                        raise ValueError("明确库龄与库龄桶冲突，请核对")
                    buckets[0].update(low=age_val, high=age_val, age=age_val)
                age_val = buckets[0]["age"]

            def weight_number(raw):
                return _parse_float_cell(raw, site_code, number_format=weight_number_format or number_format)

            weights = []
            w_unit = _pick_col(norm, ("weight_unit", "weight_units", "重量单位"))
            for default, names in (
                ("g", ("weight_g", "克重", "重量(g)", "重量g")),
                ("lb", ("weight_lb", "重量(lb)")),
                ("oz", ("weight_oz", "重量(oz)")),
                ("kg", ("weight_kg", "重量(kg)")),
                ("", ("weight", "item_weight", "重量")),
            ):
                for name in names:
                    raw = norm.get(name)
                    if not raw:
                        continue
                    if default and w_unit and WEIGHTS.get(w_unit.lower()) != WEIGHTS[default]:
                        raise ValueError("重量列单位冲突")
                    try:
                        n, factor = measurement(raw, default or w_unit or "", WEIGHTS, weight_number)
                    except ValueError as exc:
                        raise ValueError(f"重量列（可单独指定 --weight-number-format）：{exc}") from exc
                    weights.append(n * factor)

            daily_val = number(_pick_col(norm, ("daily_sales", "日销", "日均销量")))
            if daily_val is None:
                t30 = number(_pick_col(norm, ("units_shipped_t30", "30天销量")))
                if t30 is not None:
                    daily_val = t30 / 30.0
            months_val = number(_pick_col(norm, ("months", "预计月数", "清库月数")))

            cat_raw = _pick_col(norm, ("category", "品类"))
            hazard = _pick_col(norm, ("dangerous_goods_storage_type","危险品储存类型"))
            if hazard:
                if hazard.lower() in {"non-hazmat","non-dangerous goods","non-dangerous","non_hazmat",
                                      "non-dangerous goods storage","standard","普通","非危险品"}:
                    if normalize_category(cat_raw or default_category) == "hazmat":
                        raise ValueError("危险品标记冲突")
                elif normalize_category(hazard) == "hazmat":
                    cat_raw = "hazmat"
                else:
                    raise ValueError("未知危险品标记")
            size_raw = _pick_col(norm, ("size_tier", "product_size_tier", "尺寸分段"))
            net_pay = _payout(
                (number(norm.get(key), SITES[site_code].currency) for key in ("expected_net_payout", "net_payout", "预期净回款")), idx
            )

            item: dict[str, Any] = {
                **source, "source_line": idx,
                "average_only": bool(norm.get("average_quantity_on_hand") and qty_val is None),
                "cost_basis": cost_basis if ambiguous else "unit",
                "representative_age_days": age_val if bucket_age else None,
                "sku": sku,
                "store": _pick_col(norm, ("store","shop","店铺")),
                "warehouse": _pick_col(norm, ("warehouse","fulfillment_center","仓库")),
                "lot": _pick_col(norm, ("lot","批次")),
                "fnsku": norm.get("fnsku"),
                "period": _pick_col(norm, ("period","report_date","报表期间")),
                "site": site_code,
                "cost_rmb": cost_val,
                "vol": vol_field,
                "age_days": int(age_val) if age_val is not None and not bucket_age else default_age_days,
            }
            if unit_field:
                item["unit"] = unit_field
            if months_val is not None:
                if int(months_val) != months_val or months_val < 1:
                    raise ValueError("预计月数应为正整数")
                item["months"] = int(months_val)
            elif default_months is not None:
                item["months"] = default_months
            if weights:
                dims = parse_volume_input(vol_field, unit_field)[2] if len(weights) > 1 else None
                item["weight_g"] = _resolve_weights(weights, site_code, dims, size_raw or default_size_tier,
                                                    cat_raw or default_category)
            for key in ("as_of", "exit_date", "report_date"):
                if norm.get(key):
                    item[key] = norm[key]
            for field, raw in (
                ("start_year", _pick_col(norm, ("start_year", "起始年份"))),
                ("utilization_rate", norm.get("utilization_rate")),
                ("billed_weight_g", norm.get("billed_weight_g")),
                ("fx", _pick_col(norm, ("fx", "汇率"))),
                ("start_month", _pick_col(norm, ("start_month", "month", "起始月份"))),
            ):
                if raw:
                    value = number(raw)
                    if value is None or value < 0 or (value == 0 and field != "utilization_rate") or (field == "start_month" and value not in range(1, 13)):
                        raise ValueError(f"{field} 数值错误")
                    item[field] = value
            if buckets:
                count = sum(b["qty"] for b in buckets)
                if qty_val is not None and count != qty_val:
                    raise ValueError(f"库龄桶合计 {count} 与库存 {qty_val:g} 不符，请核对")
                qty_val = count
                item["age_buckets"] = buckets
            if qty_val is not None:
                item["qty"] = qty_val
            if daily_val is not None:
                item["daily_sales"] = daily_val
            if season := _pick_col(norm, ("season", "季节")):
                if season not in ("peak", "offpeak"):
                    raise ValueError("季节应为 peak 或 offpeak")
                item["season"] = season
            if cat_raw:
                item["category"] = cat_raw
            if size_raw:
                item["size_tier"] = size_raw
            if net_pay is not None:
                item["expected_net_payout"] = net_pay
            items.append(item)
        except ValueError as exc:
            raise ValueError(f"第 {idx} 行：{exc}") from exc

    if not items:
        if skipped_zero:
            raise ValueError(f"无可评估商品，跳过零库存 {len(skipped_zero)} 行，其余行缺少有效成本")
        raise ValueError(f"表格中未找到有效 RMB 成本，跳过 {len(raw_rows)} 行")
    return items


def export_batch_csv(batch_res: dict[str, Any], out_path: Path) -> None:
    """Write batch evaluation results to a UTF-8-BOM CSV file for Excel opening."""
    fieldnames = [
        "source_line", "sheet", "sku", "store","warehouse","fnsku","lot","period","cost_basis",
        "batch_qty","batch_cost_rmb","batch_storage_local","batch_storage_rmb",
        "storage_range_local_min","storage_range_local_max","issues","notes","liquidation_status",
        "site_code",
        "size_tier_label",
        "category",
        "cost_rmb",
        "cost_local",
        "half_cost_local",
        "months",
        "months_source",
        "expected_net_payout",
        "fee_schedule",
        "inventory_basis",
        "total_base",
        "total_aged",
        "total_storage",
        "total_storage_rmb",
        "remaining_half_local",
        "remaining_half_rmb",
        "retention_pct",
        "disposal_fee",
        "removal_fee",
        "status",
        "verdict",
    ]
    def safe(value):
        if isinstance(value, list):
            value = " / ".join(value)
        if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@"))
                                      or re.fullmatch(r"0\d+", value)):
            return "'" + value
        return value

    # Same-directory publication never overwrites another file, including
    # aliases of the input, symlinks, and files created during export.
    if out_path.exists() or out_path.is_symlink():
        raise ValueError("输出目标已存在或是链接，请使用新文件名")
    stream = tempfile.NamedTemporaryFile("w", dir=out_path.parent, encoding="utf-8-sig",
                                         newline="", delete=False)
    path = Path(stream.name)
    identity = os.fstat(stream.fileno())
    try:
        with stream as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for item in (*batch_res["items"], *batch_res.get("excluded", [])):
                totals = item.get("batch_totals") or {}
                low, high = totals.get("storage_range_local", (None,None))
                row = dict(item, batch_qty=totals.get("qty"), batch_cost_rmb=totals.get("total_cost_rmb"),
                           batch_storage_local=totals.get("total_storage_local"),
                           batch_storage_rmb=totals.get("total_storage_rmb"),
                           storage_range_local_min=low,storage_range_local_max=high)
                writer.writerow({k:safe(row.get(k)) for k in fieldnames})
        if not os.path.samestat(path.lstat(), identity):
            raise ValueError("临时文件身份已变")
        if os.name == "nt":
            os.rename(path, out_path)
        else:
            os.link(path, out_path)
    finally:
        try:
            if os.path.samestat(path.lstat(), identity):
                path.unlink()
        except FileNotFoundError:
            pass


def strict_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重复 JSON 字段 {key!r}")
        result[key] = value
    return result


def print_report(res: dict[str, Any]) -> None:
    """Pretty-print single SKU evaluation summary."""
    s = res["symbol"]
    fx = res["fx_to_cny"]
    m1 = res["monthly_breakdown"][0]
    title = f" [{res['sku']}]" if res.get("sku") else ""

    print("\n" + "=" * 64)
    print(f"📦{title} 站点: {res['site_name']} | 汇率: 1 {res['currency']} = {fx:.4f} RMB ({res['fx_source']})")
    print(
        f"📐 单个体积: {res['vol_m3']:.6f} m³ = {res['vol_ft3']:.6f} ft³"
        f" (计费单位: {res['vol_site_unit']} | 尺寸判定: {res['size_tier_label']})"
    )
    print(
        f"💰 总成本: ¥{res['cost_rmb']:.2f} = {s}{res['cost_local']:.2f}"
        f" | 一半基准: {s}{res['half_cost_local']:.2f} (¥{res['half_cost_rmb']:.2f})"
    )
    print("-" * 64)

    print(
        f"📅 首月费用 ({m1['calendar_month']}月·{m1['season_zh']} | 库龄 {m1['age_days'] if not m1['age_buckets'] else '分桶估算'}, 档位 {m1['tier_range']}):"
    )
    print(f"   • 基础仓储费: {s}{m1['base_fee']:.4f} /件/月 (¥{m1['base_fee']*fx:.2f})")
    if m1["utilization_fee"] is not None:
        print(f"   • 利用率附加费: {s}{m1['utilization_fee']:.4f}")
    if m1["age_buckets"]:
        print("   库龄分桶估算，整批全期仓储范围", res["batch_totals"]["storage_range_local"], res["currency"])
    aged_note = " [触发按件最低收费!]" if m1["min_unit_triggered"] else ""
    print(
        f"   • 超龄附加费: {s}{m1['aged_fee']:.4f} /件/月 (¥{m1['aged_fee']*fx:.2f}){aged_note}"
    )
    print(
        f"   • 首月仓储合计: {s}{m1['month_total']:.4f} /件/月"
        f" (¥{m1['month_total']*fx:.2f})"
    )

    if res["months"] > 1:
        print(f"\n⏳ 累计 {res['months']} 个月清库周期预测 ({res['months_source']}):")
        for row in res["monthly_breakdown"]:
            extra = f" + 利用率 {s}{row['utilization_fee']:.4f}" if row["utilization_fee"] is not None else ""
            flag = " [最低按件]" if row["min_unit_triggered"] else ""
            print(
                f"   第{row['month_index']}月 ({row['calendar_month']}月/{row['season_zh']}, "
                f"{row['age_days'] if not row['age_buckets'] else '分桶估算'}): 基础 {s}{row['base_fee']:.4f} + 超龄 {s}{row['aged_fee']:.4f}{flag}"
                f"{extra} = {s}{row['month_total']:.4f}"
            )
        print(
            f"   ▶ {res['months']}个月累计仓储+超龄费: {s}{res['total_storage']:.4f}"
            f" (¥{res['total_storage_rmb']:.2f})"
        )

    print("-" * 64)
    print("📊 【总成本一半为基准】扣费结果:")
    print(
        f"   • 剩余价值: {s}{res['remaining_half_local']:.4f} (¥{res['remaining_half_rmb']:.2f})"
    )
    print(
        f"   • 半价基准留存率: {res['retention_pct']:.2f}%"
        f"  (判断线: ≥{res['threshold_ratio']*100:.0f}% 且 ≥{s}{res['threshold_local']:.2f})"
    )

    if res["weight_g"]:
        print("-" * 64)
        print(f"🚚 退出方案费用参考 (单件重量 {res['weight_g']:.0f}g, {res['size_tier_label']}):")
        print(
            f"   • 弃置销毁费: {s}{res['disposal_fee']:.2f}/件 (¥{res['disposal_fee']*fx:.2f})"
        )
        print(
            f"   • 本地移除费: {s}{res['removal_fee']:.2f}/件 (¥{res['removal_fee']*fx:.2f})"
        )
        if res["liq_proc_fee"] is not None:
            print(
                f"   • 清算参考处理费（资格待核实）: {s}{res['liq_proc_fee']:.2f}/件 + 15%回收佣金"
            )

    if res["net_after_storage"] is not None:
        print("-" * 64)
        print(
            f"💵 实际回款测算: 预期单件净回款 {s}{res['expected_net_payout']:.2f}"
            f" - 仓储 {s}{res['total_storage']:.4f} = 净剩 {s}{res['net_after_storage']:.2f}"
        )
        if res["advantage_vs_disposal"] is not None:
            print(
                f"   • 相比直接弃置多挽回: {s}{res['advantage_vs_disposal']:.2f}/件"
            )

    if res["batch_totals"]:
        bt = res["batch_totals"]
        print("-" * 64)
        print(
            f"📦 整批汇总 ({bt['qty']} 件): 总成本 ¥{bt['total_cost_rmb']:.2f}"
            f" | 累计仓储 ¥{bt['total_storage_rmb']:.2f}"
            f" | 半价扣费后剩余 ¥{bt['total_remaining_half_rmb']:.2f}"
        )
        if bt["total_disposal_rmb"] is not None:
            print(
                f"   • 整批弃置费: {s}{bt['total_disposal_local']:.2f} (¥{bt['total_disposal_rmb']:.2f})"
                f" | 整批移除费: {s}{bt['total_removal_local']:.2f} (¥{bt['total_removal_rmb']:.2f})"
            )

    print("-" * 64)
    print(f"费表版本 {res['fee_schedule']}。整批费用{res['inventory_basis']}。")
    for note in res["notes"]:
        print(note)
    print("库龄基准日", res["as_of"], "情景最后在库日", res["last_day_in_stock"])
    if res["remaining_units"] is not None:
        print("期末剩余件数", res["remaining_units"], "目标日销", res["required_daily_sales"])
    print("清算资格", res["liquidation_status"], "计费重量 g", res["billed_weight_g"])
    print(f"🧭 建议结论: {res['verdict']}")
    print("=" * 64 + "\n")


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    p = argparse.ArgumentParser(
        description="Amazon FBA 继续清库 vs. 移除/清货 确定性计算器（标准尺寸）"
    )
    p.add_argument("--site", type=str, help="站点: US/美国, DE/德国, UK/英国")
    p.add_argument("--cost", type=float, help="单件总成本 (采购+头程, RMB)")
    p.add_argument("--vol", type=str, help="单件体积或长x宽x高, 如 0.001, 20x15x5, 10x8x2in")
    p.add_argument("--unit", type=str, help="体积单位 (m3/立方米, ft3/立方英尺; 默认跟随站点)")
    p.add_argument("--age", type=int, help="当前库龄天数 (缺失则仅列参考)")
    p.add_argument("--months", type=int, help="预计清库月数 (不传且有qty+daily-sales时自动估算)")
    p.add_argument("--year", type=int, help="起始年份")
    p.add_argument("--exit-date", help="预计最后在库日（含当天），配合 --as-of 使用")
    p.add_argument("--as-of", help="库龄对应的站点当地日期 YYYY-MM-DD")
    p.add_argument("--utilization-rate", type=float, help="已确认 US 利用率附加费 USD/ft³/月，豁免填 0")
    p.add_argument("--billed-weight-g", type=float, help="后台核实的单件退出计费重（克）")
    p.add_argument("--cost-basis", choices=("unit","batch"), help="总成本列是单件还是整批")
    p.add_argument("--cost-number-format", choices=("de","decimal-dot"))
    p.add_argument("--sheet",help="XLSX 可见工作表名")
    p.add_argument("--delimiter", choices=("tab",",",";"))
    p.add_argument("--month", type=int, choices=range(1, 13), help="起始月份 1-12 (默认当前月)")
    p.add_argument("--season", choices=["peak", "offpeak"], help="强制指定旺季/淡季")
    p.add_argument("--weight-g", type=float, help="单件重量(克)")
    p.add_argument("--weight-lb", type=float, help="单件重量(磅)")
    p.add_argument("--qty", type=int, help="在库数量(件)")
    p.add_argument("--daily-sales", type=float, help="预计日均销量(件/天)")
    p.add_argument("--net-payout", type=float, help="单件预期卖后净回款(站点货币, 扣佣金/配送/广告后)")
    p.add_argument("--sku", type=str, help="SKU 或品名标签")
    p.add_argument(
        "--category",
        type=str,
        default="standard",
        help="品类(中英文皆可): standard/普货, apparel/服装/鞋包, 或 hazmat/危险品/带电",
    )
    p.add_argument(
        "--size-tier",
        type=str,
        default="auto",
        help="尺寸分段(默认 auto 根据长宽高自动判定): auto, standard/标准大尺寸, oversize/超大件",
    )
    p.add_argument("--fx", type=float, help="自定义汇率 (1 外币 = ? RMB)")
    p.add_argument("--live-fx", action="store_true", help="尝试在线获取最新汇率(失败则回退默认值)")
    p.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p.add_argument("--batch-file", type=str, help="批量 JSON 文件路径(数组)")
    p.add_argument("--batch-stdin", action="store_true", help="从 stdin 读取批量 JSON 数组")
    p.add_argument("--number-format", choices=("auto", "de", "decimal-dot"), default="auto",
                   help="表格文本数字格式。德站三位小数有歧义时需明确指定，XLSX 数值按原值读取")
    p.add_argument("--weight-number-format", choices=("auto", "de", "decimal-dot"),
                   help="只覆盖重量列的文本数字格式，例如德式金额搭配点小数重量")
    p.add_argument("--table-file", type=str, help="直接读取卖家后台导出的 CSV/TSV/XLSX 表格路径")
    p.add_argument("--out-csv", type=str, help="可选：将批量计算结果导出为 CSV 路径")
    p.add_argument("--default-site", type=str, default="US", help="表格缺站点列时的默认站点 (默认 US)")
    p.add_argument("--default-age", type=int, help="明确指定表格缺库龄时的假设天数")
    p.add_argument("--default-months", type=int, help="表格缺月数列时的默认清库月数")
    return p


def main() -> int:
    """CLI entry point."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args()
    if (args.number_format != "auto" or args.weight_number_format) and not args.table_file:
        parser.error("--number-format 和 --weight-number-format 仅适用于表格")

    if args.sheet and (not args.table_file or Path(args.table_file).suffix.lower() != ".xlsx"):
        parser.error("--sheet 仅适用 XLSX")
    if (args.cost_number_format or args.cost_basis or args.delimiter) and not args.table_file:
        parser.error("成本列和分隔符选项仅适用于表格")
    if args.table_file or args.batch_file or args.batch_stdin:
        skipped = []
        excluded = []
        skipped_zero = []
        if sum(map(bool, (args.table_file, args.batch_file, args.batch_stdin))) != 1:
            parser.error("只能选择一个批量入口")
        if any(
            v is not None
            for v in (
                args.cost,
                args.vol,
                args.weight_g,
                args.weight_lb,
                args.billed_weight_g,
                args.qty,
                args.daily_sales,
                args.net_payout,
                args.sku,
            )
        ):
            parser.error("批量模式请逐行提供成本、体积、重量、数量、销量、净回款和 SKU")
        if args.table_file:
            items = table_to_batch_items(
                Path(args.table_file),
                default_site=args.site or args.default_site,
                default_age_days=args.age if args.age is not None else args.default_age,
                default_months=args.months if args.months is not None else args.default_months,
                skipped=skipped,
                default_unit=args.unit,
                number_format=args.number_format,
                weight_number_format=args.weight_number_format,
                skipped_zero=skipped_zero,
                default_size_tier=args.size_tier,
                default_category=args.category,
                sheet=args.sheet, delimiter="\t" if args.delimiter=="tab" else args.delimiter,
                cost_basis=args.cost_basis,cost_number_format=args.cost_number_format,excluded=excluded,
            )
        else:
            raw_text = (
                Path(args.batch_file).read_text(encoding="utf-8") if args.batch_file else sys.stdin.read()
            )
            items = json.loads(raw_text, object_pairs_hook=strict_json_object)
        if not isinstance(items, list) or not items:
            parser.error("批量输入必须是非空数据列表")
        for idx, row in enumerate(items,1):
            if not isinstance(row, dict):
                parser.error("每行必须是对象")
            for key in list(row):
                if isinstance(row[key], str) and not row[key].strip():
                    del row[key]
            row.setdefault("source_line",idx)
            row["defaults_used"] = []
            if not args.table_file and row.get("qty") is not None and _integer(row["qty"],"库存") == 0:
                excluded.append(dict(row,status="ZERO_QTY"))
            if not row.get("site") and not row.get("site_code"):
                row["site"] = args.site or args.default_site
            for k, v in dict(
                fx=args.fx,
                start_month=args.month,
                start_year=args.year, as_of=args.as_of, exit_date=args.exit_date, utilization_rate=args.utilization_rate,
                season=args.season,
                unit=args.unit,
                age_days=args.age if args.age is not None else args.default_age,
                category=args.category,
                size_tier=args.size_tier,
                months=args.months if args.months is not None else args.default_months,
            ).items():
                if row.get(k) is None and v is not None:
                    row[k] = v
                    row["defaults_used"].append(k)
        batch_res = evaluate_batch(items, use_live_fx=args.live_fx)
        batch_res["excluded"] = excluded
        batch_res["summary"]["input_count"] = len(batch_res["items"]) + len(excluded)
        if skipped_zero:
            batch_res["summary"].update(skipped_zero_qty_count=len(skipped_zero), skipped_zero_qty_rows=skipped_zero)
        batch_res["summary"].update(skipped_cost_count=len(skipped), skipped_cost_rows=skipped)
        if args.out_csv:
            json.dumps(batch_res, allow_nan=False)
            export_batch_csv(batch_res, Path(args.out_csv))
        if args.json:
            print(json.dumps(batch_res, ensure_ascii=False, allow_nan=False, indent=2))
        else:
            for item_res in batch_res["items"]:
                print_report(item_res)
            print("汇总:", json.dumps(batch_res["summary"], ensure_ascii=False, allow_nan=False))
        return 0

    if not (args.site and args.cost is not None and args.vol):
        parser.error("单条测算需提供 --site, --cost, --vol；批量测算请用 --table-file / --batch-file / --batch-stdin")

    site_code = normalize_site(args.site)
    default_unit = normalize_vol_unit(args.unit, SITES[site_code].vol_unit)
    vol_val, parsed_unit, dims = parse_volume_input(args.vol, default_unit)
    weight_g = _weight_grams(args.weight_g, args.weight_lb, site_code, dims, args.size_tier, args.category)

    res = evaluate_clearance(
        site_code=site_code,
        cost_rmb=args.cost,
        volume_val=vol_val,
        volume_unit=parsed_unit,
        age_days=args.age,
        start_year=args.year, as_of=args.as_of, exit_date=args.exit_date, utilization_rate=args.utilization_rate,
        billed_weight_g=args.billed_weight_g,
        months=args.months,
        start_month=args.month,
        season_override=args.season,
        fx_override=args.fx,
        use_live_fx=args.live_fx,
        weight_g=weight_g,
        qty=args.qty,
        daily_sales=args.daily_sales,
        expected_net_payout=args.net_payout,
        sku=args.sku,
        category=args.category,
        size_tier=args.size_tier,
        dims=dims,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, allow_nan=False, indent=2))
    else:
        print_report(res)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TypeError, KeyError, OverflowError, OSError, csv.Error, zipfile.BadZipFile, ET.ParseError) as exc:
        sys.exit(str(exc))
