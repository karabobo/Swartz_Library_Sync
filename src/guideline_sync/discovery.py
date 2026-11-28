from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from .config import Settings
from .models import GuidelineDoc

LOGGER = logging.getLogger(__name__)

OPENALEX_WORKS = "https://api.openalex.org/works"
EUROPE_PMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

EXCLUDE_TITLE_RE = re.compile(
    r"\b(?:erratum|corrigendum|correction\s+to|editorial|commentary|letter\s+to|in\s+reply|"
    r"reply\s+to|response\s+to|podcast|book\s+review|concordant\s+care|guideline\s+concordance|"
    r"adherence\s+to|compliance\s+with|implementation\s+of|survey\s+(?:of|on)|clinical\s+insights|"
    r"plain\s+language\s+summary|patient\s+guide|author\s+correction|retraction|"
    r"following\s+ASCO|following\s+ESMO|restrictive\s+eligibility)\b",
    re.I,
)

ASCO_INCLUDE_RE = re.compile(
    r"\b(?:ASCO\s+(?:Living\s+|Clinical\s+Practice\s+|Resource[\-\s]Stratified\s+)?Guideline|"
    r"ASCO\s+Rapid\s+Recommendation|"
    r"(?:ASCO[\-/](?:SIO|CAP|ASTRO|ONS|SSO|ASH|MASCC|IDSA)|(?:ONS|CSCO|ASTRO|SIO|CAP|SSO)[\-/]ASCO)\b[^:]{0,40}\bGuideline)",
    re.I,
)

ESMO_INCLUDE_RE = re.compile(
    r"\b(?:ESMO\s+Clinical\s+Practice\s+(?:Living\s+)?Guideline|"
    r"ESMO\s+Living\s+Guideline|"
    r"ESMO\s+(?:Consensus|Pan[\-\s]Asia\s+adapted)|"
    r"Pan[\-\s]Asia\s+adapted\s+ESMO\s+Clinical\s+Practice\s+Guideline|"
    r"ESMO[\-/](?:EHA|EURACAN|ESTRO|ESGO|EANO|SIOG|EONS)\s+Clinical\s+Practice\s+Guideline)",
    re.I,
)


def normalize_doi(raw: str | None) -> str:
    if not raw:
        return ""
    val = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw.strip(), flags=re.I)
    return val.strip().lower()


def is_official_guideline(title: str, org: str) -> bool:
    cleaned = re.sub(r"\s+", " ", (title or "")).strip()
    if not cleaned or EXCLUDE_TITLE_RE.search(cleaned):
        return False
    if org.upper() == "ASCO":
        return bool(ASCO_INCLUDE_RE.search(cleaned))
    if org.upper() == "ESMO":
        return bool(ESMO_INCLUDE_RE.search(cleaned))
    return False


async def _fetch_openalex_org(client: httpx.AsyncClient, org: str, settings: Settings) -> list[GuidelineDoc]:
    if org == "ASCO":
        title_filter = 'title.search:"ASCO Guideline"|"ASCO Living Guideline"|"ASCO Clinical Practice Guideline"|"ASCO Rapid Recommendation"'
    else:
        title_filter = 'title.search:"ESMO Clinical Practice Guideline"|"ESMO Living Guideline"|"ESMO Consensus"'

    filt = f"{title_filter},from_publication_date:{settings.min_year}-01-01,open_access.is_oa:true"
    docs: list[GuidelineDoc] = []
    for page in range(1, 5):
        params: dict[str, Any] = {
            "filter": filt,
            "per-page": 100,
            "page": page,
            "sort": "publication_date:desc",
            "select": "id,doi,ids,title,publication_year,publication_date,primary_location,has_content",
        }
        if settings.openalex_api_key:
            params["api_key"] = settings.openalex_api_key
        resp = await client.get(OPENALEX_WORKS, params=params)
        resp.raise_for_status()
        payload = resp.json()
        results = payload.get("results") or []
        for w in results:
            title = (w.get("title") or "").strip()
            year = int(w.get("publication_year") or 0)
            if year < settings.min_year or not is_official_guideline(title, org):
                continue
            ids = w.get("ids") or {}
            pmcid_raw = ids.get("pmcid") or ""
            pmcid_m = re.search(r"(PMC\d+)", pmcid_raw, re.I)
            wid = (w.get("id") or "").rsplit("/", 1)[-1]
            journal = ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
            has_oa_pdf = bool((w.get("has_content") or {}).get("pdf"))
            docs.append(
                GuidelineDoc(
                    org=org,
                    title=title,
                    year=year,
                    doi=normalize_doi(w.get("doi")),
                    pmcid=pmcid_m.group(1).upper() if pmcid_m else "",
                    openalex_id=wid,
                    journal=journal,
                    pub_date=str(w.get("publication_date") or ""),
                    has_openalex_pdf=has_oa_pdf,
                )
            )
        if len(results) < 100:
            break
    return docs


async def _fetch_europe_pmc_org(client: httpx.AsyncClient, org: str, settings: Settings) -> list[GuidelineDoc]:
    if org == "ASCO":
        q = (
            '(TITLE:"ASCO Guideline" OR TITLE:"ASCO Living Guideline" OR TITLE:"ASCO Clinical Practice Guideline" '
            'OR TITLE:"ASCO-SIO" OR TITLE:"ASCO-CAP") '
            f"AND IN_PMC:Y AND PUB_YEAR:[{settings.min_year} TO 2032]"
        )
    else:
        q = (
            '(TITLE:"ESMO Clinical Practice Guideline" OR TITLE:"ESMO Living Guideline" '
            'OR TITLE:"ESMO Consensus" OR TITLE:"ESMO Clinical Practice Living Guideline") '
            f"AND IN_PMC:Y AND PUB_YEAR:[{settings.min_year} TO 2032]"
        )

    resp = await client.get(
        EUROPE_PMC_SEARCH,
        params={"query": q, "pageSize": 200, "format": "json", "sort": "P_PDATE_D desc"},
    )
    resp.raise_for_status()
    rows = (resp.json().get("resultList") or {}).get("result") or []
    docs: list[GuidelineDoc] = []
    for row in rows:
        title = (row.get("title") or "").strip().rstrip(".")
        year = int(row.get("pubYear") or 0)
        if year < settings.min_year or not is_official_guideline(title, org):
            continue
        pmcid = (row.get("pmcid") or "").strip().upper()
        docs.append(
            GuidelineDoc(
                org=org,
                title=title,
                year=year,
                doi=normalize_doi(row.get("doi")),
                pmcid=pmcid,
                journal=str(row.get("journalTitle") or ""),
                pub_date=str(row.get("firstPublicationDate") or ""),
                has_openalex_pdf=False,
            )
        )
    return docs


def merge_guideline_docs(oa_docs: list[GuidelineDoc], epmc_docs: list[GuidelineDoc]) -> list[GuidelineDoc]:
    by_key: dict[str, GuidelineDoc] = {}
    for doc in oa_docs:
        by_key[doc.canonical_id] = doc
    for doc in epmc_docs:
        key = doc.canonical_id
        if key in by_key:
            existing = by_key[key]
            if not existing.pmcid and doc.pmcid:
                existing.pmcid = doc.pmcid
            if not existing.journal and doc.journal:
                existing.journal = doc.journal
        else:
            by_key[key] = doc
    return sorted(by_key.values(), key=lambda d: (d.pub_date or str(d.year), d.title), reverse=True)


async def discover_guidelines(client: httpx.AsyncClient, settings: Settings) -> tuple[list[GuidelineDoc], list[str]]:
    all_oa: list[GuidelineDoc] = []
    all_epmc: list[GuidelineDoc] = []
    errors: list[str] = []

    for org in settings.orgs:
        if org not in ("ASCO", "ESMO"):
            continue
        try:
            oa = await _fetch_openalex_org(client, org, settings)
            LOGGER.info("[%s] OpenAlex discovered %d guidelines", org, len(oa))
            all_oa.extend(oa)
        except Exception as exc:
            errors.append(f"OpenAlex {org}: {type(exc).__name__}: {exc}")
        try:
            epmc = await _fetch_europe_pmc_org(client, org, settings)
            LOGGER.info("[%s] Europe PMC discovered %d PMC guidelines", org, len(epmc))
            all_epmc.extend(epmc)
        except Exception as exc:
            errors.append(f"EuropePMC {org}: {type(exc).__name__}: {exc}")

    return merge_guideline_docs(all_oa, all_epmc), errors
