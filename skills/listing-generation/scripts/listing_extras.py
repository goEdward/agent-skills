"""Derive optional backend copy and reversible description markup locally."""
from __future__ import annotations

import html
import re
import runpy
from pathlib import Path

import kwfreq
import policy_rules
import validate_final as checks

FITTER = Path(__file__).resolve().parents[2] / "amazon-st-search-terms" / "scripts" / "st_byte_fit.py"
ST_SOURCES = {"export": "反查表", "paste": "手贴词", "mixed": "多来源", "inferred": "商品和竞品文案推导，无流量数据"}
PROMO = re.compile(
    r"\b(?:amazon|asin|best|cheapest|amazing|effective|fastest|popular|trending|new|latest|today|"
    r"available now|limited time|discount\w*|sale|free|prime|bestseller|pesticide\w*|insecticide\w*|"
    r"beste\w*|günstigste\w*|neu\w*|heute|rabatt\w*|angebot\w*|gratis|beliebt\w*|pestizid\w*)\b", re.I)


def description_code(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"</?[a-zA-Z][^>]*>|&(?:amp|lt|gt|quot|nbsp|#\w+);", text, re.I):
        raise ValueError("Provide plain text, without existing HTML or encoded entities")
    # AMZ123 turns loose breaks into separate paragraphs and drops blank lines.
    # Keep soft breaks inside a single paragraph. Only style standalone headings.
    lines = text.split("\n")
    markup = []
    for i, line in enumerate(lines):
        value = html.escape(line, quote=False)
        if (not (i and lines[i - 1].strip()) and i + 1 < len(lines) and lines[i + 1].strip()
                and re.fullmatch(r"[^\W\d_][\w &’'()/-]{0,59}:?", line)):
            value = f"<b>{value}</b>"
        markup.append(value)
    code = "<p>" + "<br>".join(markup) + "</p>"
    if len(code) > checks.DESCRIPTION_LIMIT:
        raise ValueError(f"Description Code is {len(code)}/{checks.DESCRIPTION_LIMIT} characters")
    restored = re.sub(r"</?b>", "", code[3:-4]).replace("<br>", "\n")
    if html.unescape(restored) != text:
        raise ValueError("Description Code failed round-trip verification")
    return code


def search_terms(data, final, leads, specs):
    source = data.get("st_source", "inferred")
    candidates = data.get("st_candidates")
    if candidates is None:
        source = "inferred"
        # Legacy payloads have no separate ST review. Keep only phrases used in the copy.
        copy = "\n".join([final.get("highlights", ""), *final.get("bullets", [])])
        candidates = [s["term"] for s in specs if checks.strict_phrase_found(copy, s["term"])]
    if not isinstance(source, str) or source not in ST_SOURCES or checks.string_list(candidates) is None:
        raise ValueError("check st_source and supply st_candidates as a list of strings")
    result = dict(source=ST_SOURCES[source], search_terms="")
    if not FITTER.is_file():
        return dict(result, note="缺少同仓库 ST 字节校验脚本，暂不输出搜索词")
    fit = runpy.run_path(str(FITTER))
    names = [final.get("own_brand", ""), *final.get("competitor_brands", []),
             *final.get("compatibility_targets", []), *(lead for _, lead in leads)]
    brands = kwfreq.brand_pattern(n for n in names if isinstance(n, str))
    blocked = [*final.get("blocked_terms", []), *final.get("pending_blocked_terms", [])]
    patterns = (*policy_rules.HIGH_RISK_PATTERNS, *checks.UNSUPPORTED_MARKETING_PATTERNS,
                *(p for _, p in checks.NONRECOVERABLE_PATTERNS.get(final.get("marketplace"), ())))

    def excluded(text):
        for b in blocked:
            if isinstance(b, str):
                b = {"term": b}
            if b.get("term") and checks.phrase_found(text, b["term"], b.get("match", "phrase")):
                return True
        return False

    def unsafe(text):
        if (brands and brands.search(text)) or PROMO.search(text) or re.search(r"\d", text):
            return True
        return excluded(text) or any(re.search(p, text, re.I) for p in patterns)

    # Keep title overlap for reviewed multiword queries. Standalone repeats
    # and unreviewed fallback terms do not justify spending the byte budget.
    reviewed = data.get("st_candidates") is not None
    title_words = set(kwfreq.tokens(final.get("title", "")))
    us = final.get("marketplace") == "US"
    words = []
    for phrase in candidates:
        if unsafe(phrase) or re.search(r"\b(?:not|without|no|kein\w*|ohne|nicht)\b", phrase, re.I):
            continue
        tokens = [w for w in fit["normalize_term"](phrase)
                  if re.fullmatch(r"[a-zà-öø-ɏ]{2,}", w) and w not in kwfreq.STOP]
        allow_overlap = reviewed and len(set(tokens)) > 1
        for word in tokens:
            if not allow_overlap and (word in title_words or (
                    us and any(kwfreq.same_form(word, old, "US") for old in title_words))):
                continue
            if word in words or (us and any(kwfreq.same_form(word, old, "US") for old in words)):
                continue
            words.append(word)
    fitted = fit["fit_terms"](words, 250)
    # Recheck after joining and fitting to the byte limit.
    if not fitted["search_terms"] or unsafe(fitted["search_terms"]):
        return dict(result, note="未找到可安全提交的补充词，留空")
    # Translate complete retained phrases only. Never count Chinese in the byte budget.
    translations = data.get("st_zh", {})
    if isinstance(translations, dict):
        kept = {k: v for k, v in translations.items()
                if isinstance(k, str) and k.strip() and f" {k} " in f" {fitted['search_terms']} "}
        order = sorted(kept, key=lambda k: f" {fitted['search_terms']} ".index(f" {k} "))
        if (" ".join(order) == fitted["search_terms"] and
                all(isinstance(v, str) and re.search(r"[\u3400-\u9fff]", v)
                    and len(v.splitlines()) == 1 for v in kept.values())):
            translation = "、".join(kept[k].strip() for k in order)
            if excluded(translation) or (brands and brands.search(translation)):
                return dict(result, blocked_translation=True)
            result["zh"] = translation
    return {**result, **fitted}
