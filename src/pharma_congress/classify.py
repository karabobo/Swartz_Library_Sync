from __future__ import annotations

import hashlib
import re
from urllib.parse import unquote

from .models import CongressDocument

# Ordered most-specific first so "ESMO GI" matches before "ESMO", "ASCO GU" before "ASCO", etc.
CONGRESS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ASCO-GI", re.compile(r"\bASCO[\s\-_]*GI\b|\bGI[\s\-_]*ASCO\b", re.I)),
    ("ASCO-GU", re.compile(r"\bASCO[\s\-_]*GU\b|\bGU[\s\-_]*ASCO\b", re.I)),
    ("ASCO-BT", re.compile(r"\bASCO[\s\-_]*Breakthrough\b", re.I)),
    ("ESMO-GI", re.compile(r"\bESMO[\s\-_]*GI\b|\bESMO[\s\-_]+Gastrointestinal\b", re.I)),
    ("ESMO-Gyn", re.compile(r"\bESMO[\s\-_]*(?:Gyn|Gynaecological|Gynecological)\b", re.I)),
    ("ESMO-Breast", re.compile(r"\bESMO[\s\-_]*Breast\b", re.I)),
    ("ESMO-Asia", re.compile(r"\bESMO[\s\-_]*Asia\b", re.I)),
    ("ESMO-IO", re.compile(r"\bESMO[\s\-_]*I[\-_]?O\b", re.I)),
    ("ESMO-TAT", re.compile(r"\bESMO[\s\-_]*TAT\b", re.I)),
    ("AACR-NCI-EORTC", re.compile(r"\b(?:AACR[\s\-_]*NCI[\s\-_]*EORTC|EORTC[\s\-_]*NCI[\s\-_]*AACR|ENA)\b", re.I)),
    ("ASCO", re.compile(r"\bASCO\b", re.I)),
    ("ESMO", re.compile(r"\bESMO\b", re.I)),
    ("WCLC", re.compile(r"\b(?:WCLC|IASLC)\b", re.I)),
    ("ELCC", re.compile(r"\bELCC\b", re.I)),
    ("AACR", re.compile(r"\bAACR\b", re.I)),
    ("SABCS", re.compile(r"\bSABCS\b", re.I)),
    ("ASH", re.compile(r"\bASH\b")),  # Case-sensitive to avoid matching "wash"/"cash"
    ("EHA", re.compile(r"\bEHA\b")),
    ("SITC", re.compile(r"\bSITC\b", re.I)),
    ("ASGCT", re.compile(r"\bASGCT\b", re.I)),
    ("SGO", re.compile(r"\bSGO\b")),
    ("ASTRO", re.compile(r"\bASTRO\b")),
    ("EULAR", re.compile(r"\bEULAR\b", re.I)),
    ("ACR", re.compile(r"\bACR\b")),
    ("AHA", re.compile(r"\bAHA\b")),
    ("ACC", re.compile(r"\bACC\b")),
    ("ESC", re.compile(r"\bESC\b")),
    ("ADA", re.compile(r"\bADA\b")),
    ("EASD", re.compile(r"\bEASD\b", re.I)),
    ("JBCS", re.compile(r"\bJBCS\b", re.I)),
    ("JSMO", re.compile(r"\bJSMO\b", re.I)),
    ("CSCO", re.compile(r"\bCSCO\b", re.I)),
    ("ACCP", re.compile(r"\bACCP\b", re.I)),
    ("ISPOR", re.compile(r"\bISPOR\b", re.I)),
    ("MASCC", re.compile(r"\bMASCC\b", re.I)),
    ("EBMT", re.compile(r"\bEBMT\b", re.I)),
    ("ICML", re.compile(r"\bICML\b", re.I)),
    ("SOHO", re.compile(r"\bSOHO\b")),
    ("IMS", re.compile(r"\bIMS\b")),
    ("AUA", re.compile(r"\bAUA\b")),
    ("EAU", re.compile(r"\bEAU\b")),
    ("SNO", re.compile(r"\bSNO\b")),
    ("NANETS", re.compile(r"\bNANETS\b", re.I)),
    ("ENETS", re.compile(r"\bENETS\b", re.I)),
    ("CTOS", re.compile(r"\bCTOS\b", re.I)),
    ("NCCN", re.compile(r"\bNCCN\b", re.I)),
    ("WORLD-ADC", re.compile(r"\bWorld[\s\-_]*ADC\b", re.I)),
    ("ECTRIMS", re.compile(r"\bECTRIMS\b", re.I)),
    ("ACTRIMS", re.compile(r"\bACTRIMS\b", re.I)),
    ("AAN", re.compile(r"\bAAN\b")),
    ("EAN", re.compile(r"\bEAN\b")),
    ("MDA", re.compile(r"\bMDA\b")),
    ("WMS", re.compile(r"\bWMS\b")),
    ("CMSC", re.compile(r"\bCMSC\b", re.I)),
    ("IWWM", re.compile(r"\bIWWM\b", re.I)),
)

YEAR_RE = re.compile(r"(?<!\d)(20(?:1[89]|2\d|3[0-2]))(?!\d)")

JUNK_PDF_RE = re.compile(
    r"(?:privacy[\s\-_]*policy|terms[\s\-_]*(?:of[\s\-_]*use|and[\s\-_]*conditions)|cookie[\s\-_]*policy|"
    r"code[\s\-_]*of[\s\-_]*(?:conduct|ethics)|modern[\s\-_]*slavery|whistleblow|tax[\s\-_]*strategy|"
    r"annual[\s\-_]*report|form[\s\-_]*10[\-_]?[kq]|proxy[\s\-_]*statement|corporate[\s\-_]*governance|"
    r"bylaws|charter|esg[\s\-_]*report|sustainability[\s\-_]*report|gender[\s\-_]*pay|"
    r"prescribing[\s\-_]*information|medication[\s\-_]*guide|patient[\s\-_]*brochure|package[\s\-_]*insert)",
    re.I,
)

ORAL_RE = re.compile(r"(?:^|[\s\-_/])(oral|mini[\s\-_]*oral|plenary|proffered|late[\s\-_]*breaking[\s\-_]*oral)(?:$|[\s\-_/.])", re.I)
POSTER_RE = re.compile(r"(?:^|[\s\-_/])(poster|e[\-_]?poster|tip[\s\-_]*poster|trial[\s\-_]*in[\s\-_]*progress)(?:$|[\s\-_/.])", re.I)
PRESENTATION_RE = re.compile(r"(?:^|[\s\-_/])(presentation|slides?|deck|symposium|keynote|webcast)(?:$|[\s\-_/.])", re.I)
ABSTRACT_RE = re.compile(r"(?:^|[\s\-_/])(abstract|encore)(?:$|[\s\-_/.])", re.I)
JOURNAL_RE = re.compile(
    r"(?:^|[\s\-_/])(manuscript|reprint|nejm|lancet|jco|jama|nature|science|blood|annals[\s\-_]*of[\s\-_]*oncology|cancer[\s\-_]*discovery|plos|clinical[\s\-_]*cancer[\s\-_]*research)(?:$|[\s\-_/.])",
    re.I,
)


def extract_congress(*texts: str) -> str:
    combined = re.sub(r"[_/]+", " ", " ".join(unquote(t or "") for t in texts))
    for label, pattern in CONGRESS_PATTERNS:
        if pattern.search(combined):
            return label
    return ""


def extract_year(*texts: str) -> str:
    # Strip CMS upload folder dates before searching for congress year
    for text in texts:
        decoded = unquote(text or "")
        cleaned = re.sub(r"/wp-content/uploads/\d{4}/\d{2}/", "/", decoded)
        cleaned = re.sub(r"/sites/default/files/[^/]+/\d{4}-\d{2}/", "/", cleaned)
        normalized = re.sub(r"[_/]+", " ", cleaned)
        # Prefer year near a congress keyword (prefer year right after congress name, e.g. ASCO 2021)
        for _, pattern in CONGRESS_PATTERNS:
            m = pattern.search(normalized)
            if m:
                after = normalized[m.end() : min(len(normalized), m.end() + 24)]
                ym = YEAR_RE.search(after)
                if ym:
                    return ym.group(1)
                before = normalized[max(0, m.start() - 16) : m.start()]
                ym = YEAR_RE.search(before)
                if ym:
                    return ym.group(1)
        years = YEAR_RE.findall(cleaned)
        if years:
            return years[-1]
    for text in texts:
        years = YEAR_RE.findall(unquote(text or ""))
        if years:
            return years[0]
    return ""


def classify_doc_type(title: str = "", url: str = "", section_hint: str = "") -> str:
    hint = f" {section_hint} "
    decoded_url = f" {unquote(url)} "
    text = f" {title} {decoded_url} "

    if re.search(r"\babstracts?\b", hint, re.I):
        return "abstract"
    if re.search(r"\bposters?\b", hint, re.I):
        return "poster"
    if re.search(r"\b(?:oral|presentations?)\b", hint, re.I):
        return "oral" if ORAL_RE.search(text) else "presentation"

    if ORAL_RE.search(text):
        return "oral"
    if POSTER_RE.search(text):
        return "poster"
    if PRESENTATION_RE.search(text):
        return "presentation"
    if ABSTRACT_RE.search(text):
        return "abstract"
    if JOURNAL_RE.search(text):
        return "publication"
    # If a congress name is explicitly present on a publications/conference PDF, treat as presentation/poster
    if extract_congress(title, url):
        return "poster"
    return "publication"


def is_junk_pdf(url: str, title: str = "") -> bool:
    combined = f"{unquote(url)} {title}"
    return bool(JUNK_PDF_RE.search(combined))


def _slug(value: str, max_len: int = 64) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "_", (value or "").strip()).strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned[:max_len].strip("_")


def build_filename(doc: CongressDocument) -> str:
    year = doc.year or "UnknownYear"
    congress = _slug(doc.congress, 24) if doc.congress else "Congress"
    company = _slug(doc.company, 24) or _slug(doc.source_id, 24)
    type_map = {
        "oral": "Oral",
        "poster": "Poster",
        "presentation": "Presentation",
        "abstract": "Abstract",
        "publication": "Publication",
    }
    kind = type_map.get(doc.doc_type, "Poster")
    title_slug = _slug(doc.title, 60) or "Material"
    short_hash = hashlib.sha256(doc.url.encode("utf-8")).hexdigest()[:6]
    return f"{year}_{congress}_{company}_{kind}_{title_slug}_{short_hash}.pdf"
