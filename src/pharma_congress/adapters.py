from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Protocol
from urllib.parse import urljoin, unquote, urlparse

import httpx
import yaml
from bs4 import BeautifulSoup, Tag

from .classify import classify_doc_type, extract_congress, extract_year, is_junk_pdf
from .models import CongressDocument, SourceSpec

LOGGER = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

PDF_URL_RE = re.compile(r"\.pdf(?:$|[?#])", re.I)
GENERIC_ANCHOR_TEXT = {
    "download", "download pdf", "view", "view pdf", "view poster", "download poster",
    "view presentation", "download presentation", "pdf", "click here", "read more",
    "open", "full text", "poster", "presentation", "slides", "oral presentation",
}


class SourceAdapter(Protocol):
    async def discover(
        self,
        client: httpx.AsyncClient,
        spec: SourceSpec,
        min_year: int = 2025,
        request_delay: float = 1.0,
    ) -> list[CongressDocument]: ...


def load_sources(path: Path) -> list[SourceSpec]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = []
    for raw in data.get("sources") or []:
        known = {"id", "company", "company_zh", "adapter", "url", "enabled", "notes"}
        extra = {k: v for k, v in raw.items() if k not in known}
        items.append(
            SourceSpec(
                id=str(raw["id"]).strip(),
                company=str(raw["company"]).strip(),
                company_zh=str(raw.get("company_zh") or raw["company"]).strip(),
                adapter=str(raw.get("adapter") or "html_pdf").strip(),
                url=str(raw["url"]).strip(),
                enabled=bool(raw.get("enabled", True)),
                notes=str(raw.get("notes") or "").strip(),
                extra=extra,
            )
        )
    return items


def _clean_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


def _strip_title_prefix(value: str) -> str:
    return re.sub(
        r"^(?:(?:download|view|open)\s+)?(?:(?:poster|oral|presentation|slides?|abstract)\s+)?(?:for|of)\s+",
        "",
        _clean_text(value),
        flags=re.I,
    ).strip()


def _filename_stem(url: str) -> str:
    path = unquote(urlparse(url).path)
    name = path.rsplit("/", 1)[-1]
    stem = re.sub(r"\.pdf$", "", name, flags=re.I)
    return _clean_text(stem.replace("_", " ").replace("-", " "))


def _extract_anchor_context(anchor: Tag, url: str) -> tuple[str, str]:
    """Return (best_title, surrounding_context) for a PDF link."""
    link_text = _clean_text(anchor.get_text(" ", strip=True))
    attr_title = _clean_text(anchor.get("title") or anchor.get("aria-label") or "")

    # Climb up a few levels to find a card/row/article container for context
    container_text = ""
    heading_text = ""
    node: Tag | None = anchor.parent if isinstance(anchor.parent, Tag) else None
    for _ in range(5):
        if node is None:
            break
        if node.name in ("tr", "li", "article", "section") or (
            node.name == "div" and len(_clean_text(node.get_text(" ", strip=True))) <= 900
        ):
            for tag_name in ("h1", "h2", "h3", "h4", "h5", "strong"):
                h = node.find(tag_name)
                if h and _clean_text(h.get_text(" ", strip=True)):
                    heading_text = _clean_text(h.get_text(" ", strip=True))
                    break
            text_val = _clean_text(node.get_text(" ", strip=True))
            if len(text_val) > len(link_text):
                container_text = text_val[:800]
            if node.name in ("tr", "li", "article") or heading_text:
                break
        node = node.parent if isinstance(node.parent, Tag) else None

    candidates = [
        attr_title if attr_title.lower() not in GENERIC_ANCHOR_TEXT else "",
        link_text if link_text.lower() not in GENERIC_ANCHOR_TEXT and len(link_text) >= 8 else "",
        heading_text if heading_text.lower() not in GENERIC_ANCHOR_TEXT and len(heading_text) >= 6 else "",
        _filename_stem(url),
    ]
    title = next((c for c in candidates if c), "Congress Material")
    context = " ".join(part for part in (attr_title, link_text, heading_text, container_text) if part)
    return title[:240], context


class GenericHtmlPdfAdapter:
    """Discovers direct PDF links from a public HTML publications/posters page."""

    async def discover(
        self,
        client: httpx.AsyncClient,
        spec: SourceSpec,
        min_year: int = 2025,
        request_delay: float = 1.0,
    ) -> list[CongressDocument]:
        resp = await client.get(spec.url, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        base_url = str(resp.url)
        soup = BeautifulSoup(resp.text, "html.parser")

        docs: list[CongressDocument] = []
        seen_urls: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            if not href or href.startswith(("javascript:", "mailto:", "#")):
                continue
            full_url = urljoin(base_url, href)
            if not PDF_URL_RE.search(full_url):
                continue
            if full_url in seen_urls:
                continue
            seen_urls.add(full_url)

            title, context = _extract_anchor_context(a, full_url)
            if is_junk_pdf(full_url, title):
                continue

            congress = extract_congress(title, full_url, context)
            year = extract_year(title, full_url, context)
            doc_type = classify_doc_type(title=title, url=full_url, section_hint=context[:160])
            docs.append(
                CongressDocument(
                    source_id=spec.id,
                    company=spec.company,
                    title=title,
                    url=full_url,
                    source_page=base_url,
                    congress=congress,
                    year=year,
                    doc_type=doc_type,
                )
            )
        return docs


class BeOneAdapter:
    """Adapter for BeOne Medicines (BeiGene) public MedInfo congress portal."""

    async def discover(
        self,
        client: httpx.AsyncClient,
        spec: SourceSpec,
        min_year: int = 2025,
        request_delay: float = 1.0,
    ) -> list[CongressDocument]:
        resp = await client.get(spec.url, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        base_url = str(resp.url)
        soup = BeautifulSoup(resp.text, "html.parser")

        docs: list[CongressDocument] = []
        seen_urls: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            if "/CongressDocuments/" not in href or not PDF_URL_RE.search(href):
                continue
            full_url = urljoin(base_url, href)
            if full_url in seen_urls:
                continue
            seen_urls.add(full_url)

            title = _clean_text(a.get("title") or a.get_text(" ", strip=True)) or _filename_stem(full_url)
            ext_id = _clean_text(a.get("data-id") or "")
            # Find nearest preceding heading (Posters / Presentations / Abstracts)
            section_hint = ""
            prev_h = a.find_previous(["h3", "h4", "h5"])
            if prev_h:
                section_hint = _clean_text(prev_h.get_text(" ", strip=True))

            congress = extract_congress(full_url, title, section_hint)
            year = extract_year(full_url, title)
            doc_type = classify_doc_type(title=title, url=full_url, section_hint=section_hint)
            docs.append(
                CongressDocument(
                    source_id=spec.id,
                    company=spec.company,
                    title=title[:240],
                    url=full_url,
                    source_page=base_url,
                    congress=congress,
                    year=year,
                    doc_type=doc_type,
                    external_id=f"beone:{ext_id}" if ext_id else "",
                )
            )
        return docs


class DaiichiSankyoAdapter:
    """Adapter for Daiichi Sankyo public DataSource congress portal."""

    CONGRESS_LINK_RE = re.compile(r"/congresses/-/view/congress/\d+/[^\"'\s<>]+", re.I)
    DOC_LINK_RE = re.compile(r"/documents/d/datahub/[^\"'\s<>]+", re.I)

    async def discover(
        self,
        client: httpx.AsyncClient,
        spec: SourceSpec,
        min_year: int = 2025,
        request_delay: float = 1.0,
    ) -> list[CongressDocument]:
        resp = await client.get(spec.url, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        base_url = str(resp.url)
        soup = BeautifulSoup(resp.text, "html.parser")

        congress_urls: list[tuple[str, str]] = []
        seen_pages: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = (a.get("href") or "").strip()
            if not self.CONGRESS_LINK_RE.search(href):
                continue
            full = urljoin(base_url, href)
            if full in seen_pages:
                continue
            seen_pages.add(full)
            slug_label = unquote(full.rsplit("/", 1)[-1]).replace("+", " ")
            # Skip old congresses before fetching their detail pages
            yr = extract_year(slug_label)
            if yr and int(yr) < min_year:
                continue
            congress_urls.append((full, slug_label))

        docs: list[CongressDocument] = []
        seen_doc_urls: set[str] = set()
        for idx, (page_url, congress_label) in enumerate(congress_urls):
            if idx > 0 and request_delay > 0:
                await asyncio.sleep(request_delay)
            try:
                cresp = await client.get(page_url, headers=DEFAULT_HEADERS)
                cresp.raise_for_status()
            except Exception as exc:
                LOGGER.warning("Daiichi Sankyo congress page failed (%s): %s", page_url, exc)
                continue

            csoup = BeautifulSoup(cresp.text, "html.parser")
            for a in csoup.find_all("a", href=True):
                href = (a.get("href") or "").strip()
                if not self.DOC_LINK_RE.search(href):
                    continue
                doc_url = urljoin(str(cresp.url), href)
                if doc_url in seen_doc_urls:
                    continue
                seen_doc_urls.add(doc_url)

                title, context = _extract_anchor_context(a, doc_url)
                clean_title = _strip_title_prefix(title) or title
                congress = extract_congress(congress_label, doc_url, title) or _clean_text(re.sub(r"\b20\d{2}\b", "", congress_label))
                year = extract_year(congress_label, doc_url, title)
                doc_type = classify_doc_type(title=title, url=doc_url, section_hint=context[:160])
                docs.append(
                    CongressDocument(
                        source_id=spec.id,
                        company=spec.company,
                        title=clean_title[:240],
                        url=doc_url,
                        source_page=page_url,
                        congress=congress,
                        year=year,
                        doc_type=doc_type,
                    )
                )
        return docs


class SanityPublicationsAdapter:
    """Adapter for Next.js + Sanity CMS publication pages embedding JSON records with cdn.sanity.io PDFs."""

    PDF_OBJ_RE = re.compile(
        r'"file"\s*:\s*\{[^{}]*"filename"\s*:\s*"([^"]+)"[^{}]*"url"\s*:\s*"(https://cdn\.sanity\.io/files/[^"]+\.pdf)"',
        re.I,
    )
    TEXT_FIELD_RE = re.compile(r'"text"\s*:\s*"((?:[^"\\]|\\.)+)"')
    DATE_RE = re.compile(r'"publishedDate"\s*:\s*"(\d{4}-\d{2}-\d{2})"')

    async def discover(
        self,
        client: httpx.AsyncClient,
        spec: SourceSpec,
        min_year: int = 2025,
        request_delay: float = 1.0,
    ) -> list[CongressDocument]:
        resp = await client.get(spec.url, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        raw = resp.text.replace('\\"', '"')

        docs: list[CongressDocument] = []
        seen_urls: set[str] = set()
        for m in self.PDF_OBJ_RE.finditer(raw):
            orig_filename, pdf_url = m.group(1), m.group(2)
            if pdf_url in seen_urls:
                continue
            seen_urls.add(pdf_url)
            if is_junk_pdf(pdf_url, orig_filename):
                continue

            before = raw[max(0, m.start() - 700) : m.start()]
            after = raw[m.end() : min(len(raw), m.end() + 500)]
            desc_texts = self.TEXT_FIELD_RE.findall(before)
            title_texts = self.TEXT_FIELD_RE.findall(after)
            date_m = self.DATE_RE.search(after) or self.DATE_RE.search(before)

            meeting_label = _clean_text(title_texts[0]) if title_texts else ""
            desc_label = _clean_text(desc_texts[-1]) if desc_texts else ""
            pub_date = date_m.group(1) if date_m else ""
            best_title = desc_label or _filename_stem(orig_filename)

            congress = extract_congress(meeting_label, orig_filename, best_title)
            year = extract_year(meeting_label, orig_filename, pub_date, best_title)
            doc_type = classify_doc_type(title=best_title, url=orig_filename, section_hint=meeting_label)
            docs.append(
                CongressDocument(
                    source_id=spec.id,
                    company=spec.company,
                    title=best_title[:240],
                    url=pdf_url,
                    source_page=str(resp.url),
                    congress=congress,
                    year=year,
                    doc_type=doc_type,
                )
            )
        return docs


ADAPTERS: dict[str, SourceAdapter] = {
    "html_pdf": GenericHtmlPdfAdapter(),
    "beone": BeOneAdapter(),
    "daiichi_sankyo": DaiichiSankyoAdapter(),
    "sanity_publications": SanityPublicationsAdapter(),
}


def get_adapter(name: str) -> SourceAdapter:
    if name not in ADAPTERS:
        raise ValueError(f"Unknown adapter: {name}")
    return ADAPTERS[name]
