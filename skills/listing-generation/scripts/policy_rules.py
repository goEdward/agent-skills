#!/usr/bin/env python3
"""Shared hard-policy patterns for listing classification and final validation."""

from __future__ import annotations

import re


HIGH_RISK_TYPES = {
    "certification",
    "bpa_free",
    "food_contact",
    "non_toxic",
    "medical",
    "child_safety",
    "pet_safety",
    "antibacterial",
    "electrical_safety",
    "fire_resistance",
    "waterproof_rating",
    "leakproof",
    "load_capacity",
    "temperature_rating",
    "precision",
    "filter_class",
    "filtration_efficiency",
    "allergy_suitability",
    "lifespan",
    "environmental",
    "regulated_performance",
}

EXACT_MATERIAL_GRADE_PATTERNS = (
    r"\b(?:304L?|316L?|18/8|18/10)(?:er)?(?:[\s-]+grade)?[\s-]*"
    r"(?:stainless[\s-]+steel|edelstahl\w*)\b",
    r"\b(?:stainless[\s-]+steel|edelstahl\w*)[\s-]*"
    r"(?:(?:grade|type|typ|werkstoff|aisi)[\s:#-]*)?(?:304L?|316L?|18/8|18/10)\b",
    r"\b(?:aisi|sus|ss)[\s-]?(?:304L?|316L?)\b",
)


HIGH_RISK_PATTERNS = EXACT_MATERIAL_GRADE_PATTERNS + (
    r"\b(?:free\s+(?:of|from)|contains?\s+no|frei\s+von|ohne|enthält\s+kein\w*)\s+"
    r"(?:bpa|bisphenol[\s-]*a|lead|blei|phthalates?|phthalate[n]?|pfas|pfoa|latex)\b",
    r"\bbisphenol[\s-]*a[\s-]?(?:free|frei\w*)\b",
    r"\b(?:water[\s-]?repellent|repels?\s+water|weist\s+wasser\s+ab)\b",
    # English
    r"\bbpa[\s-]?free\b", r"\bfood[\s-]?grade\b", r"\bfood[\s-]?contact\b",
    r"\bnon[\s-]?toxic\b", r"\bchild[\s-]?safe\b", r"\bsafe\s+for\s+children\b",
    r"\bpet[\s-]?safe\b", r"\bsafe\s+for\s+pets\b", r"\bantibacterial\b",
    r"\bantimicrobial\b", r"\bmedical[\s-]?grade\b",
    r"\bhypoallergenic\b", r"\bwater[\s-]?(?:proof|resistant)\b",
    r"\bleak[\s-]?proof\b", r"\b(?:flame|fire)[\s-]?resistant\b",
    r"\bload\s+capacity\b", r"\bscratch[\s-]?resistant\b", r"\bshatter[\s-]?proof\b",
    r"\beco[\s-]?friendly\b", r"\bbiodegradable\b", r"\bcarbon\s+neutral\b",
    r"\bsustainable(?:\s+certified)?\b", r"\bfood[\s-]?safe\b",
    r"\bsafe\s+for\s+food\b", r"\blead[\s-]?free\b", r"\bphthalate[\s-]?free\b",
    r"\bpfas[\s-]?free\b", r"\bpfoa[\s-]?free\b", r"\blatex[\s-]?free\b",
    r"\bheat[\s-]?resistant\b", r"\brecyclable\b",
    r"\b(?:true[\s-]+)?hepa\b", r"\bh(?:13|14)\b",
    r"\ballergy[\s-]?friendly\b", r"\bsuitable\s+for\s+allergy\s+sufferers\b",
    # German
    r"\bbpa[\s-]?frei\w*\b", r"\blebensmittelecht\w*\b",
    r"\blebensmittelgeeignet\w*\b", r"\bkontakt\s+mit\s+lebensmitteln\b",
    r"\bungiftig\w*\b", r"\bschadstofffrei\w*\b", r"\bkindersicher\w*\b",
    r"\btiersicher\w*\b", r"\bantibakteriell\w*\b", r"\bantimikrobiell\w*\b",
    r"\bwasserdicht\w*\b", r"\bwasserabweisend\w*\b", r"\bauslaufsicher\w*\b",
    r"\bleckagefrei\w*\b", r"\b(?:flammhemmend|feuerfest)\w*\b",
    r"\btragf(?:ä|a)higkeit\b", r"\bkratzfest\w*\b", r"\bbruchsicher\w*\b",
    r"\bumweltfreundlich\w*\b", r"\bbiologisch\s+abbaubar\w*\b",
    r"\bklimaneutral\w*\b", r"\bnachhaltig\w*\b", r"\brecycelbar\w*\b",
    r"\bbleifrei\w*\b", r"\bphthalatfrei\w*\b", r"\bpfas[\s-]?frei\w*\b",
    r"\bpfoa[\s-]?frei\w*\b", r"\blatexfrei\w*\b",
    r"\bhitzebest(?:ä|a)ndig\w*\b", r"\btemperaturbest(?:ä|a)ndig\w*\b",
    r"\ballergikergeeignet\w*\b", r"\bfür\s+allergiker\s+geeignet\b",
)

UNSUPPORTED_MARKETING_PATTERNS = (
    # English
    r"\bbest\b", r"\buniversal\b", r"\bfits\s+all\b", r"\bunbreakable\b",
    r"\bprofessional[\s-]?grade\b", r"\bcommercial[\s-]?grade\b", r"\bpremium\b",
    r"\bdurable\b", r"\bheavy[\s-]?duty\b", r"\bhigh[\s-]?quality\b",
    r"\beasy\s+to\s+use\b",
    # German. Deliberately do not match besteht or beständig.
    r"\bbeste(?:r|s|n|m)?\b", r"\buniversell\w*\b", r"\bunzerbrechlich\w*\b",
    r"\bprofessionell\w*\b", r"\bgewerblich\w*\b", r"\bpremium\w*\b",
    r"\blanglebig\w*\b", r"\bhochwertig\w*\b", r"\bstrapazierf(?:ä|a)hig\w*\b",
    r"\beinfach\s+zu\s+bedienen\b",
)

DE_NON_COMMERCIAL_DISCLAIMER_RE = re.compile(
    r"\b(?:"
    r"nicht\s+für\s+(?:den\s+)?gewerblich\w*|"
    r"nicht[\s-]+gewerblich\w*|"
    r"kein(?:e|en|er|es|em)?\s+gewerblich\w*"
    r")",
    re.IGNORECASE,
)

NEGATIVE_RISK_DISCLAIMER_RE = re.compile(
    r"\b(?:"
    # English negative capability disclaimers (exclude safety claims like non-toxic)
    r"(?:not\s+|non[\s-])(?:"
    r"water[\s-]?(?:proof|resistant)|leak[\s-]?proof|heat[\s-]?resistant|"
    r"(?:flame|fire)[\s-]?resistant|scratch[\s-]?resistant|shatter[\s-]?proof|"
    r"food[\s-]?(?:grade|safe|contact)|medical[\s-]?grade|"
    r"child[\s-]?safe|pet[\s-]?safe|antibacterial|antimicrobial|"
    r"allergy[\s-]?friendly"
    r")|"
    r"not\s+(?:safe\s+for\s+(?:food|children|pets)|for\s+food\s+contact|"
    r"suitable\s+for\s+allergy\s+sufferers)|"
    # German negative capability disclaimers
    r"nicht\s+(?:"
    r"wasserdicht\w*|wasserabweisend\w*|auslaufsicher\w*|leckagefrei\w*|"
    r"hitzebest(?:ä|a)ndig\w*|temperaturbest(?:ä|a)ndig\w*|"
    r"flammhemmend\w*|feuerfest\w*|kratzfest\w*|bruchsicher\w*|"
    r"lebensmittelecht\w*|lebensmittelgeeignet\w*|kindersicher\w*|"
    r"tiersicher\w*|antibakteriell\w*|antimikrobiell\w*|"
    r"allergikergeeignet\w*|für\s+allergiker\s+geeignet|"
    r"für\s+(?:den\s+)?kontakt\s+mit\s+lebensmitteln"
    r")"
    r")\b",
    re.IGNORECASE,
)


ZH_NEGATIVE_RISK_DISCLAIMER_RE = re.compile(
    r"(?:不防水|非防水|不防漏|非防漏|不耐高温|不耐热|不耐温|"
    r"非食品级|不是食品级|不可接触食品|不适用于食品接触|"
    r"不防火|非防火|非阻燃|不阻燃|不抗菌|非抗菌|不抑菌|"
    r"不适合过敏人群|非儿童安全|非宠物安全)"
)


def strip_non_commercial_disclaimer(text: str) -> str:
    """Remove German non-commercial disclaimers before marketing-claim scans."""
    return DE_NON_COMMERCIAL_DISCLAIMER_RE.sub("", text or "")


def strip_negative_risk_disclaimers(text: str) -> str:
    """Remove explicit negative capability caveats before high-risk claim scans."""
    normalized = re.sub(r"[\u2010-\u2015\u2212\ufe63\uff0d]", "-", text or "")
    # Preserve a capability claim where a second negation reverses a disclaimer.
    def remove(match):
        return match.group() if re.search(r"\b(?:not|nicht|non)[\s-]+$", normalized[:match.start()], re.I) else ""
    return NEGATIVE_RISK_DISCLAIMER_RE.sub(remove, normalized)


def strip_zh_negative_risk_disclaimers(text: str) -> str:
    """Remove explicit Chinese negative capability caveats before translation risk scans."""
    return ZH_NEGATIVE_RISK_DISCLAIMER_RE.sub(
        lambda m: m.group() if re.search(r"(?:并非|不是|并不|非|不)$", text[:m.start()]) else "", text or "")

# These claims remain prohibited even when a seller asks to enable them.
NONRECOVERABLE_PATTERNS = {
    "US": (
        ("best", r"\bbest\b"),
        ("universal", r"\buniversal\b"),
        ("fits all", r"\bfits\s+all\b"),
        ("cure", r"\bcur(?:e|es|ed|ing)\b"),
    ),
    "DE": (
        ("beste", r"\bbeste(?:r|s|n|m)?\b"),
        ("universell", r"\buniversell\w*\b"),
        ("passt für alle", r"\bpasst\s+für\s+alle\b"),
        ("heilt", r"\bheil(?:t|en|te|ung)\w*\b"),
    ),
}

NONRECOVERABLE_TRANSLATION_PATTERNS = (
    ("最佳", r"最佳"),
    ("通用/万能", r"(?:通用|万能)"),
    ("适合所有", r"适合所有"),
    ("治愈", r"治愈"),
)

# Chinese certification wording must pair with the corresponding source claim.
# Keep marks and approval/clearance distinct; a confirmed unrelated B is not enough.
CERTIFICATION_TRANSLATION_RULES = (
    ("CE符合", r"\bCE[\s-]+(?:compliant|conform\w*|konform\w*)\b|\bcomplies\s+with\s+CE\b",
     r"(?:符合\s*CE|CE\s*(?:符合|合规))"),
    ("FDA登记", r"\bFDA[\s-]+(?:registered|registration|registriert\w*)\b|\bregistered\s+with\s+(?:the\s+)?FDA\b",
     r"FDA\s*(?:登记|注册)"),
    ("UL批准", r"\bUL[\s-]+(?:approved|approval|zugelassen)\b", r"UL\s*(?:批准|审核|核准)"),
    ("CE认证", r"\bCE[\s-]+(?:certified|certification|zertifizier\w*)\b",
     r"(?<![A-Za-z0-9])CE\s*认证"),
    ("CE标志", r"\bCE[\s-]+(?:marked|marking|mark|gekennzeichnet|Kennzeichnung)\b",
     r"(?<![A-Za-z0-9])CE\s*(?:标志|标记|标识)"),
    ("FDA批准", r"\bFDA[\s-]+(?:approved|approval|zugelassen|Zulassung)\b",
     r"(?<![A-Za-z0-9])FDA\s*(?:批准|核准)"),
    ("FDA许可", r"\bFDA[\s-]+(?:cleared|clearance)\b",
     r"(?<![A-Za-z0-9])FDA\s*(?:许可|准许)"),
    ("FDA认证", r"\bFDA[\s-]+(?:certified|certification|zertifizier\w*)\b",
     r"(?<![A-Za-z0-9])FDA\s*认证"),
    ("UL列名", r"\bUL[\s-]+(?:listed|listing|gelistet)\b",
     r"(?<![A-Za-z0-9])UL\s*(?:列名|列入名录)"),
    ("UL认证", r"\bUL[\s-]+(?:certified|certification|zertifizier\w*)\b",
     r"(?<![A-Za-z0-9])UL\s*认证"),
    ("ETL列名", r"\bETL[\s-]+(?:listed|listing|gelistet)\b",
     r"(?<![A-Za-z0-9])ETL\s*(?:列名|列入名录)"),
    ("ETL认证", r"\bETL[\s-]+(?:certified|certification|zertifizier\w*)\b",
     r"(?<![A-Za-z0-9])ETL\s*认证"),
    ("FCC认证", r"\bFCC[\s-]+(?:certified|certification|zertifizier\w*)\b",
     r"(?<![A-Za-z0-9])FCC\s*认证"),
    ("LFGB声明", r"\bLFGB\b", r"(?<![A-Za-z0-9])LFGB(?![A-Za-z0-9])"),
    ("CPSIA声明", r"\bCPSIA\b", r"(?<![A-Za-z0-9])CPSIA(?![A-Za-z0-9])"),
    ("食品安全认证", r"\bcertified[\s-]+food[\s-]?safe\b",
     r"(?:食品安全认证|经认证(?:的)?食品安全)"),
)

# Classification and source scanning accept the same finite certification
# forms as bilingual pairing, including spaces, hyphens and German forms.
HIGH_RISK_PATTERNS += tuple(
    source for _label, source, _translation in CERTIFICATION_TRANSLATION_RULES
)

HIGH_RISK_TRANSLATION_PATTERNS = (
    ("洗后或反复使用后的性能", r"(?:洗涤?后|反复使用后|多次使用后)[^。；\n]{0,12}(?:保持原|不变形|不褪色|牢牢附着|不脱落)"),
    (
        "精确材质等级",
        r"(?<!\d)(?:304L?|316L?|18/8|18/10)\s*(?:(?:级|号|型)\s*)?不锈钢|"
        r"不锈钢\s*(?:(?:等级|牌号|型号|类型)\s*)?(?:304L?|316L?|18/8|18/10)(?![A-Za-z0-9])|"
        r"(?<![A-Za-z0-9])(?:AISI|SUS|SS)[\s-]?(?:304L?|316L?)(?![A-Za-z0-9])",
    ),
    ("成分排除声明", r"(?:不含有?|无|未添加)\s*(?:BPA|双酚\s*A|铅|邻苯二甲酸酯|PFAS|PFOA|乳胶)"),
    ("食品接触声明", r"(?:食品级|食品接触|可接触食品)"),
    ("无毒声明", r"无毒"),
    ("儿童或宠物安全声明", r"(?:儿童安全|宠物安全|对儿童安全|对宠物安全)"),
    ("抗菌声明", r"(?:抗菌|抑菌)"),
    ("防水或防漏声明", r"(?:防水|防漏|不漏水|拒水|防泼水)"),
    ("防火声明", r"(?:阻燃|防火)"),
    (
        "环保声明",
        r"(?:环保|可持续(?!(?:使用|照明|工作|运行|运转|输出|供电|保温|保冷|加热|制冷|亮灯|发光|续航|喷雾|冲洗|提供|\s*\d))|可回收|可降解|碳中和)",
    ),
    (
        "过滤等级",
        r"(?<![A-Za-z0-9])(?:true[\s-]+)?hepa(?![A-Za-z0-9])|"
        r"(?<![A-Za-z0-9])h(?:13|14)(?![A-Za-z0-9])",
    ),
    ("过敏适用性", r"(?:适合过敏人群|过敏友好)"),
    (
        "过滤效率",
        r"(?:过滤|捕获|去除)[^。；\n]{0,40}\d{1,3}(?:[.,]\d+)?\s*%|"
        r"\d{1,3}(?:[.,]\d+)?\s*%[^。；\n]{0,40}(?:颗粒|过滤)",
    ),
    (
        "粒径过滤性能",
        r"(?:过滤|颗粒)[^。；\n]{0,40}\d+(?:[.,]\d+)?\s*(?:微米|µm|μm)|"
        r"\d+(?:[.,]\d+)?\s*(?:微米|µm|μm)[^。；\n]{0,40}(?:过滤|颗粒)",
    ),
    ("承重声明", r"(?:承重|可承受)[^。；\n]{0,30}\d"),
    ("耐温声明", r"(?:耐温|耐热|可承受温度)[^。；\n]{0,30}\d"),
    ("精度声明", r"(?:精度|准确度|误差|公差)[^。；\n]{0,30}\d|±\s*\d"),
    ("寿命声明", r"(?:寿命|可使用|持续)[^。；\n]{0,30}\d+(?:小时|次|年)"),
)

# Extra test-dependent forms that are often expressed without a named claim type.
TEST_DEPENDENT_PATTERNS = (
    (
        "retention after washing or repeated use",
        r"\b(?:(?:keeps?|retains?|holds?) (?:its |their )?(?:shape|colou?r)|stays? in place)"
        r" (?:even )?(?:after|through) (?:washing|repeated (?:use|washes))\b|"
        r"\b(?:behält|behalten|bleibt|bleiben) (?:auch )?(?:nach dem Waschen|bei wiederholtem Gebrauch)"
        r" (?:die |ihre? |seine? )?(?:Form|Farbe|haften)\b",
    ),
    (
        "filtration efficiency",
        r"\b(?:filter\w*|filtr\w*|capture\w*|remove\w*|retain\w*)\b"
        r"[^.;\n]{0,80}\b\d{1,3}(?:[.,]\d+)?\s*%|"
        r"\b\d{1,3}(?:[.,]\d+)?\s*%[^.;\n]{0,80}"
        r"\b(?:filtration|filtering|particles?|filterleistung|partikel)\b",
    ),
    (
        "particle-size performance",
        r"\b(?:filter\w*|filtr\w*|particle\w*|partikel\w*)\b"
        r"[^.;\n]{0,80}\b\d+(?:[.,]\d+)?\s*(?:microns?|µm|μm|mikrometer)\b",
    ),
    (
        "load rating",
        r"\b(?:supports?\s+up\s+to|load\s+capacity|rated\s+for|"
        r"trägt\s+bis|belastbar\s+bis|tragfähigkeit)\b[^.;\n]{0,50}\d|"
        r"\b(?:holds?|supports?|trägt)\s+(?:up\s+to\s+|bis\s+zu\s+)?"
        r"(?:\d+(?:[.,]\d+)?|[a-zäöüß]+(?:[\s-][a-zäöüß]+){0,2})\s*(?:kg|lbs?|pounds?|kilograms?|kilogramm|pfund)\b",
    ),
    (
        "temperature rating",
        r"\b(?:rated\s+to|withstands?\s+up\s+to|safe\s+up\s+to|"
        r"temperatur\w*\s+bis|hitzebeständig\s+bis)\b[^.;\n]{0,50}\d",
    ),
    (
        "precision or tolerance",
        r"(?:±\s*\d|\b(?:accuracy|precision|tolerance|genauigkeit|präzision|toleranz)\b[^.;\n]{0,50}\d)",
    ),
    (
        "tested lifespan",
        r"\b(?:lasts?\s+(?:up\s+to\s+)?\d|rated\s+for\s+\d|"
        r"lebensdauer\s+(?:von|bis)\s+\d+|hält\s+bis\s+zu\s+\d+)\b|"
        r"\b(?:operates?|runs?|lasts?|funktioniert|hält)\s+(?:for\s+|bis\s+zu\s+)?"
        r"(?:\d+|[a-zäöüß]+)\s+(?:years?|jahre[n]?|hours?|stunden)\b",
    ),
)

ALL_HIGH_RISK_SOURCE_PATTERNS = HIGH_RISK_PATTERNS + tuple(
    pattern for _label, pattern in TEST_DEPENDENT_PATTERNS
)

REGULATED_DELIVERABLE_PATTERNS = tuple(
    (f"regulated claim {index}", pattern)
    for index, pattern in enumerate(HIGH_RISK_PATTERNS, start=1)
) + TEST_DEPENDENT_PATTERNS

PACKAGE_DISCLOSURE_PATTERNS = {
    "US": re.compile(
        r"\b(?:package\s+(?:includes?|contents?)|set\s+(?:includes?|contains?|contents?)|"
        r"comes?\s+with|included)\b|\b\d+\s*(?:piece|pc)[-\s]?set\b|"
        r"\b\d+[-\s]?pack\b",
        re.IGNORECASE,
    ),
    "DE": re.compile(
        r"\b(?:lieferumfang|im\s+set\s+(?:enthalten|enthaltene)|"
        r"mitgeliefert\w*|enthalten\w*)\b|\b\d+[-\s]?teilig\w*\s+set\b",
        re.IGNORECASE,
    ),
}
