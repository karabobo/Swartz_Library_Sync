from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from pharma_congress.adapters import (
    BeOneAdapter,
    DaiichiSankyoAdapter,
    GenericHtmlPdfAdapter,
    SanityPublicationsAdapter,
    load_sources,
)
from pharma_congress.classify import build_filename, classify_doc_type, extract_congress, extract_year, is_junk_pdf
from pharma_congress.config import Settings
from pharma_congress.gdrive import sanitize_app_properties
from pharma_congress.models import CongressDocument, SourceSpec, SyncItemResult, SyncSummary
from pharma_congress.notify import build_feishu_card
from pharma_congress.runner import doc_matches_filters


def test_classify_congress_year_and_type():
    url = "https://www.beonemedinfo.com/CongressDocuments/2026/07/Pietrantonio_HERIZON-GEA-01_ESMO-GI_Presentation_2026.pdf"
    assert extract_congress(url) == "ESMO-GI"
    assert extract_year(url) == "2026"
    assert classify_doc_type(title="HERIZON-GEA-01", url=url) == "presentation"

    # Prefer congress year over WP upload folder year
    wp_url = "https://nuvationbio.com/wp-content/uploads/2026/05/ASCO-2021-Poster_Zhou.pdf"
    assert extract_congress(wp_url) == "ASCO"
    assert extract_year(wp_url) == "2021"
    assert classify_doc_type(url=wp_url) == "poster"

    # Case-sensitive ASH avoids false positive on "wash"
    assert extract_congress("Brain wash mechanism 2025") == ""
    assert extract_congress("ASH 2025 Oral Presentation") == "ASH"
    assert classify_doc_type("ASH 2025 Oral Presentation") == "oral"

    assert is_junk_pdf("https://example.com/privacy-policy.pdf", "Privacy Policy")
    assert not is_junk_pdf("https://example.com/ASCO-2026-Poster.pdf", "Phase 3 Poster")


def test_build_filename_and_app_properties_clamping():
    doc = CongressDocument(
        source_id="daiichi_sankyo",
        company="Daiichi Sankyo",
        title="DESTINY-Breast09: Trastuzumab Deruxtecan + Pertuzumab Primary Analysis",
        url="https://datasourcebydaiichisankyo.com/documents/d/datahub/asco-2025_t-dxd_oral",
        source_page="https://datasourcebydaiichisankyo.com/congresses",
        congress="ASCO",
        year="2025",
        doc_type="oral",
    )
    fn = build_filename(doc)
    assert fn.startswith("2025_ASCO_Daiichi_Sankyo_Oral_DESTINY_Breast09")
    assert fn.endswith(".pdf")

    props = sanitize_app_properties({"title": "中" * 80, "company": "Daiichi Sankyo"})
    assert len("title".encode("utf-8")) + len(props["title"].encode("utf-8")) <= 115
    assert props["company"] == "Daiichi Sankyo"


def test_beone_and_daiichi_and_generic_adapters():
    beone_html = """
    <html><body>
      <h4>Posters</h4>
      <a href="/CongressDocuments/2026/07/Moehler_BGB-A317-305_ESMO-GI_Poster_2026.pdf"
         title="RATIONALE-305 3-year follow-up" data-id="5001">Download</a>
      <h4>Abstracts</h4>
      <a href="/CongressDocuments/2026/10/Ermann_ASH_Abstract_2026.pdf"
         title="CLL abstract" data-id="5002">Download</a>
    </body></html>
    """
    ds_index = """
    <html><body>
      <a href="https://datasourcebydaiichisankyo.com/congresses/-/view/congress/40601/WCLC+2025">WCLC 2025</a>
      <a href="https://datasourcebydaiichisankyo.com/congresses/-/view/congress/10001/ASCO+2022">ASCO 2022</a>
    </body></html>
    """
    ds_wclc = """
    <html><body>
      <div class="pub-card">
        <h3>TROPION-Lung01 Updated OS Analysis</h3>
        <a href="/documents/d/datahub/wclc-2025_dato-dxd_oral_final">View Oral</a>
      </div>
    </body></html>
    """
    generic_html = """
    <html><body>
      <article>
        <h3>ASCO 2026 Phase 2 Results for NVL-520</h3>
        <a href="https://cdn.example.com/asco-2026-poster.pdf">Download PDF</a>
      </article>
      <a href="/privacy-policy.pdf">Privacy Policy</a>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "beonemedinfo" in u:
            return httpx.Response(200, text=beone_html)
        if u.endswith("/congresses"):
            return httpx.Response(200, text=ds_index)
        if "WCLC+2025" in u:
            return httpx.Response(200, text=ds_wclc)
        return httpx.Response(200, text=generic_html)

    async def _run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            b_docs = await BeOneAdapter().discover(
                client,
                SourceSpec("beone", "BeOne Medicines", "百济神州", "beone", "https://www.beonemedinfo.com/congresses-publications"),
            )
            assert len(b_docs) == 2
            assert b_docs[0].doc_type == "poster"
            assert b_docs[0].congress == "ESMO-GI"
            assert b_docs[1].doc_type == "abstract"

            ds_docs = await DaiichiSankyoAdapter().discover(
                client,
                SourceSpec("daiichi_sankyo", "Daiichi Sankyo", "第一三共", "daiichi_sankyo", "https://datasourcebydaiichisankyo.com/congresses"),
                min_year=2025,
                request_delay=0,
            )
            assert len(ds_docs) == 1
            assert ds_docs[0].congress == "WCLC"
            assert ds_docs[0].year == "2025"
            assert ds_docs[0].doc_type == "oral"

            g_docs = await GenericHtmlPdfAdapter().discover(
                client,
                SourceSpec("legend_biotech", "Legend Biotech", "传奇生物", "html_pdf", "https://legendbiotech.com/conference-materials/"),
            )
            assert len(g_docs) == 1
            assert g_docs[0].congress == "ASCO"
            assert g_docs[0].year == "2026"

        sanity_html = (
            '{\\"description\\":[{\\"children\\":[{\\"text\\":\\"NVL-249 AKT1 E17K preclinical poster\\"}]}],'
            '\\"file\\":{\\"filename\\":\\"ENA_2026_-_AKT1_E17K_poster_final.pdf\\",'
            '\\"url\\":\\"https://cdn.sanity.io/files/8miuua0t/production/abc123.pdf\\"},'
            '\\"publishedDate\\":\\"2026-11-19\\",\\"title\\":[{\\"children\\":[{\\"text\\":\\"ENA 2026\\"}]}]}'
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, text=sanity_html))) as sc:
            s_docs = await SanityPublicationsAdapter().discover(
                sc,
                SourceSpec("nuvalent", "Nuvalent", "Nuvalent", "sanity_publications", "https://nuvalent.com/publications"),
            )
            assert len(s_docs) == 1
            assert s_docs[0].congress == "AACR-NCI-EORTC"
            assert s_docs[0].year == "2026"
            assert s_docs[0].doc_type == "poster"
            assert "NVL-249" in s_docs[0].title

    asyncio.run(_run())


def test_sources_yaml_and_feishu_card():
    specs = load_sources(Path("sources.yaml"))
    assert len(specs) >= 15
    ids = {s.id for s in specs}
    assert {"daiichi_sankyo", "beone", "nuvalent", "legend_biotech", "tg_therapeutics", "avidity", "karyopharm", "zymeworks"}.issubset(ids)

    settings = Settings(min_year=2025, include_types=("poster", "oral", "presentation"))
    doc_ok = CongressDocument("beone", "BeOne", "Test", "https://x/a.pdf", "https://x", "ASCO", "2026", "poster")
    doc_old = CongressDocument("beone", "BeOne", "Old", "https://x/b.pdf", "https://x", "ASCO", "2023", "poster")
    doc_abs = CongressDocument("beone", "BeOne", "Abs", "https://x/c.pdf", "https://x", "ASCO", "2026", "abstract")
    assert doc_matches_filters(doc_ok, settings)
    assert not doc_matches_filters(doc_old, settings)
    assert not doc_matches_filters(doc_abs, settings)

    summary = SyncSummary(
        sources_scanned=9,
        discovered=120,
        uploaded=[SyncItemResult(doc=doc_ok, status="uploaded", filename="2026_ASCO_BeOne_Poster_Test_123456.pdf")],
    )
    card = build_feishu_card(settings, summary)
    assert card["msg_type"] == "interactive"
    assert "BeOne" in card["card"]["elements"][0]["content"]
