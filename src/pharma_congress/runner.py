from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .adapters import DEFAULT_HEADERS, get_adapter, load_sources
from .classify import build_filename
from .config import Settings
from .gdrive import GoogleDriveSync
from .models import CongressDocument, SourceSpec, SyncItemResult, SyncSummary
from .notify import send_feishu_notification

LOGGER = logging.getLogger(__name__)
MIN_PDF_BYTES = 4096


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_local_manifest(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 1, "items": {}, "hashes": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("version", 1)
    data.setdefault("items", {})
    data.setdefault("hashes", {})
    return data


def save_local_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def filter_sources(specs: list[SourceSpec], settings: Settings) -> list[SourceSpec]:
    out = []
    for s in specs:
        if not s.enabled:
            continue
        sid = s.id.lower()
        if settings.include_sources and sid not in settings.include_sources:
            continue
        if settings.exclude_sources and sid in settings.exclude_sources:
            continue
        out.append(s)
    return out


def doc_matches_filters(doc: CongressDocument, settings: Settings) -> bool:
    if settings.include_types and doc.doc_type.lower() not in settings.include_types:
        return False
    if doc.year:
        try:
            if int(doc.year) < settings.min_year:
                return False
        except ValueError:
            pass
    return True


async def _download_pdf(client: httpx.AsyncClient, url: str) -> bytes:
    resp = await client.get(url, headers=DEFAULT_HEADERS, follow_redirects=True, timeout=60.0)
    resp.raise_for_status()
    data = resp.content
    if len(data) < MIN_PDF_BYTES or not data[:8].lstrip().startswith(b"%PDF"):
        raise ValueError(f"Not a valid PDF (size={len(data)}, content-type={resp.headers.get('content-type', '')})")
    return data


async def run_sync(settings: Settings) -> SyncSummary:
    summary = SyncSummary()
    all_specs = load_sources(settings.sources_file)
    specs = filter_sources(all_specs, settings)

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=20.0),
        follow_redirects=True,
    ) as client:
        drive: GoogleDriveSync | None = GoogleDriveSync(settings, client=client) if settings.gdrive_enabled else None

        manifest = load_local_manifest(settings.state_file)
        if drive and settings.gdrive_sync_state:
            try:
                remote_manifest = await drive.download_state_json()
                if remote_manifest:
                    manifest = remote_manifest
                    manifest.setdefault("items", {})
                    manifest.setdefault("hashes", {})
            except Exception as exc:
                LOGGER.warning("Could not load remote manifest from Drive: %s", exc)

        known_items: dict[str, Any] = manifest["items"]
        known_hashes: dict[str, Any] = manifest["hashes"]

        discovered_docs: list[CongressDocument] = []
        for spec in specs:
            summary.sources_scanned += 1
            try:
                adapter = get_adapter(spec.adapter)
                docs = await adapter.discover(
                    client,
                    spec,
                    min_year=settings.min_year,
                    request_delay=settings.request_delay_seconds,
                )
                LOGGER.info("[%s] discovered %d candidate documents", spec.id, len(docs))
                discovered_docs.extend(docs)
            except Exception as exc:
                msg = f"{spec.company} ({spec.id}): {type(exc).__name__}: {exc}"
                LOGGER.warning("Source failed: %s", msg)
                summary.source_errors.append(msg)

        summary.discovered = len(discovered_docs)

        candidates: list[CongressDocument] = []
        for doc in discovered_docs:
            if not doc_matches_filters(doc, settings):
                summary.filtered_out += 1
                continue
            if doc.doc_id in known_items:
                summary.skipped += 1
                continue
            candidates.append(doc)

        if settings.limit is not None:
            candidates = candidates[: settings.limit]

        if settings.dry_run:
            for doc in candidates:
                summary.dry_run_candidates.append(
                    SyncItemResult(doc=doc, status="dry_run", filename=build_filename(doc))
                )
            return summary

        sem = asyncio.Semaphore(settings.max_concurrency)
        manifest_lock = asyncio.Lock()
        manifest_dirty = False

        async def process_one(doc: CongressDocument) -> None:
            nonlocal manifest_dirty
            filename = build_filename(doc)
            async with sem:
                if settings.request_delay_seconds > 0:
                    await asyncio.sleep(settings.request_delay_seconds)
                try:
                    raw = await _download_pdf(client, doc.url)
                    digest = hashlib.sha256(raw).hexdigest()
                    async with manifest_lock:
                        if digest in known_hashes:
                            known_items[doc.doc_id] = {
                                "url": doc.url,
                                "sha256": digest,
                                "filename": known_hashes[digest],
                                "company": doc.company,
                                "congress": doc.congress,
                                "year": doc.year,
                                "doc_type": doc.doc_type,
                                "title": doc.title,
                                "synced_at": _now_iso(),
                            }
                            manifest_dirty = True
                            summary.skipped += 1
                            return

                    if settings.download_dir:
                        settings.download_dir.mkdir(parents=True, exist_ok=True)
                        (settings.download_dir / filename).write_bytes(raw)

                    drive_file_id = ""
                    if drive:
                        drive_file_id = await drive.upload_bytes(
                            settings.gdrive_target_folder,
                            filename,
                            raw,
                            mime_type="application/pdf",
                            app_properties={
                                "source": "pharma_congress",
                                "company": doc.company,
                                "congress": doc.congress,
                                "year": doc.year,
                                "doc_type": doc.doc_type,
                                "sha256": digest[:16],
                            },
                            overwrite_existing=True,
                        )

                    res = SyncItemResult(
                        doc=doc,
                        status="uploaded",
                        filename=filename,
                        drive_file_id=drive_file_id,
                        sha256=digest,
                        size_bytes=len(raw),
                    )
                    async with manifest_lock:
                        known_items[doc.doc_id] = {
                            "url": doc.url,
                            "sha256": digest,
                            "filename": filename,
                            "drive_file_id": drive_file_id,
                            "company": doc.company,
                            "congress": doc.congress,
                            "year": doc.year,
                            "doc_type": doc.doc_type,
                            "title": doc.title,
                            "synced_at": _now_iso(),
                        }
                        known_hashes[digest] = filename
                        manifest_dirty = True
                        summary.uploaded.append(res)
                except Exception as exc:
                    LOGGER.warning("Failed %s (%s): %s", doc.company, doc.url, exc)
                    summary.failed.append(
                        SyncItemResult(doc=doc, status="failed", filename=filename, error=str(exc))
                    )

        await asyncio.gather(*(process_one(doc) for doc in candidates))

        if manifest_dirty:
            manifest["updated_at"] = _now_iso()
            save_local_manifest(settings.state_file, manifest)
            if drive and settings.gdrive_sync_state:
                await drive.upload_state_json(manifest)

        if settings.feishu_webhook_url:
            try:
                await send_feishu_notification(settings, summary, client)
            except Exception as exc:
                LOGGER.warning("Feishu notification failed: %s", exc)

    return summary
