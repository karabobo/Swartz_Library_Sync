from __future__ import annotations

import asyncio

import httpx

from guideline_sync.config import Settings
from guideline_sync.discovery import is_official_guideline, merge_guideline_docs, normalize_doi
from guideline_sync.downloader import download_guideline_pdf
from guideline_sync.gdrive import sanitize_app_properties
from guideline_sync.models import GuidelineDoc, SyncItemResult, SyncSummary
from guideline_sync.notify import build_feishu_card


def test_guideline_title_filter():
    assert is_official_guideline("Therapy for Stage IV Non-Small Cell Lung Cancer With Driver Alterations: ASCO Living Guideline", "ASCO")
    assert is_official_guideline("Treatment of Stage IB to III Nasopharyngeal Carcinoma: CSCO-ASCO Guideline", "ASCO")
    assert not is_official_guideline("Vaccination of Adults With Cancer: ASCO Guideline Clinical Insights", "ASCO")
    assert not is_official_guideline("Providing ASCO Guideline Concordant Care in Community Clinics", "ASCO")
    assert not is_official_guideline("Erratum to ASCO Living Guideline on NSCLC", "ASCO")

    assert is_official_guideline("Metastatic colorectal cancer: ESMO Clinical Practice Guideline for diagnosis, treatment and follow-up", "ESMO")
    assert is_official_guideline("Pan-Asia adapted ESMO Clinical Practice Guideline for the management of patients with metastatic CRC", "ESMO")
    assert is_official_guideline("ESMO Clinical Practice Guideline Express Update on the management of epithelial ovarian cancer", "ESMO")
    assert not is_official_guideline("Corrigendum to ESMO Clinical Practice Guideline on lung cancer", "ESMO")


def test_merge_and_filename_and_app_properties():
    a = GuidelineDoc(org="ESMO", title="Cervical cancer: ESMO Clinical Practice Guideline", year=2026, doi="10.1016/j.esmoop.2026.106071", openalex_id="W7214230800", has_openalex_pdf=True)
    b = GuidelineDoc(org="ESMO", title="Cervical cancer: ESMO Clinical Practice Guideline", year=2026, doi="10.1016/j.esmoop.2026.106071", pmcid="PMC13728282")
    merged = merge_guideline_docs([a], [b])
    assert len(merged) == 1
    assert merged[0].pmcid == "PMC13728282"
    assert merged[0].has_openalex_pdf is True
    fn = merged[0].build_filename()
    assert fn.startswith("2026_ESMO_Guideline_Cervical_cancer")
    assert fn.endswith(".pdf")

    assert normalize_doi("https://doi.org/10.1200/JCO-26-01958") == "10.1200/jco-26-01958"
    props = sanitize_app_properties({"title": "中" * 90, "org": "ESMO"})
    assert len("title".encode()) + len(props["title"].encode()) <= 115


def test_dual_channel_downloader_and_feishu_card():
    fake_pdf = b"%PDF-1.7\n" + b"0" * 10000

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "content.openalex.org" in u:
            return httpx.Response(404)
        if "list-type=2" in u:
            xml = "<ListBucketResult><Contents><Key>PMC13728282.1/mmc1.pdf</Key></Contents><Contents><Key>PMC13728282.1/PMC13728282.1.pdf</Key></Contents></ListBucketResult>"
            return httpx.Response(200, text=xml)
        if "PMC13728282.1/PMC13728282.1.pdf" in u:
            return httpx.Response(200, content=fake_pdf)
        return httpx.Response(404)

    async def _run():
        doc = GuidelineDoc(org="ESMO", title="Cervical cancer: ESMO Clinical Practice Guideline", year=2026, pmcid="PMC13728282", openalex_id="W7214230800", has_openalex_pdf=True)
        settings = Settings(openalex_api_key="test-key")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            res = await download_guideline_pdf(client, doc, settings)
            assert res is not None
            data, channel = res
            assert channel == "pmc_s3"
            assert data.startswith(b"%PDF")

    asyncio.run(_run())

    summary = SyncSummary(
        discovered=40,
        uploaded=[SyncItemResult(doc=GuidelineDoc(org="ASCO", title="NSCLC Living Guideline", year=2026), status="uploaded", filename="2026_ASCO_Guideline_NSCLC_abc123.pdf")],
    )
    card = build_feishu_card(Settings(), summary)
    assert card["msg_type"] == "interactive"
    assert "ASCO 2026" in card["card"]["elements"][0]["content"]
