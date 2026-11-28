from __future__ import annotations

import re

import httpx

from .config import Settings
from .models import GuidelineDoc

OPENALEX_CONTENT = "https://content.openalex.org/works/{wid}.pdf"
PMC_S3_BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"
MIN_PDF_BYTES = 8192


def _is_valid_pdf(data: bytes) -> bool:
    return len(data) >= MIN_PDF_BYTES and data[:8].lstrip().startswith(b"%PDF")


async def _download_from_openalex(client: httpx.AsyncClient, doc: GuidelineDoc, settings: Settings) -> bytes | None:
    if not (doc.openalex_id and doc.has_openalex_pdf and settings.openalex_api_key):
        return None
    url = OPENALEX_CONTENT.format(wid=doc.openalex_id)
    resp = await client.get(url, params={"api_key": settings.openalex_api_key}, timeout=60.0)
    if resp.status_code == 200 and _is_valid_pdf(resp.content):
        return resp.content
    return None


async def _download_from_pmc_s3(client: httpx.AsyncClient, doc: GuidelineDoc) -> bytes | None:
    if not doc.pmcid or not re.fullmatch(r"PMC\d+", doc.pmcid):
        return None
    listing = await client.get(f"{PMC_S3_BUCKET}/", params={"list-type": 2, "prefix": f"{doc.pmcid}."}, timeout=20.0)
    if listing.status_code != 200:
        return None
    keys = [k for k in re.findall(r"<Key>([^<]+)</Key>", listing.text) if k.lower().endswith(".pdf")]
    if not keys:
        return None
    # Prefer the main article PDF (e.g. PMC13728282.1/PMC13728282.1.pdf) over supplement mmc1.pdf
    main_key = next((k for k in keys if doc.pmcid.lower() in k.rsplit("/", 1)[-1].lower()), None)
    if not main_key:
        main_key = next((k for k in keys if not re.match(r"^mmc\d+\.pdf$", k.rsplit("/", 1)[-1], re.I)), keys[0])
    resp = await client.get(f"{PMC_S3_BUCKET}/{main_key}", timeout=60.0)
    if resp.status_code == 200 and _is_valid_pdf(resp.content):
        return resp.content
    return None


async def download_guideline_pdf(
    client: httpx.AsyncClient,
    doc: GuidelineDoc,
    settings: Settings,
) -> tuple[bytes, str] | None:
    data = await _download_from_openalex(client, doc, settings)
    if data:
        return data, "openalex_content"
    data = await _download_from_pmc_s3(client, doc)
    if data:
        return data, "pmc_s3"
    return None
