from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .config import Settings
from .discovery import discover_guidelines
from .downloader import download_guideline_pdf
from .gdrive import GoogleDriveSync
from .models import GuidelineDoc, SyncItemResult, SyncSummary
from .notify import send_feishu_notification

LOGGER = logging.getLogger(__name__)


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


async def run_sync(settings: Settings) -> SyncSummary:
    summary = SyncSummary()
    headers = {"User-Agent": f"VeraMed-GuidelineSync/1.0 (mailto:{settings.contact_email})"}

    async with httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(60.0, connect=20.0), follow_redirects=True) as client:
        drive: GoogleDriveSync | None = GoogleDriveSync(settings, client=client) if settings.gdrive_enabled else None

        manifest = load_local_manifest(settings.state_file)
        if drive and settings.gdrive_sync_state:
            try:
                remote = await drive.download_state_json()
                if remote:
                    manifest = remote
                    manifest.setdefault("items", {})
                    manifest.setdefault("hashes", {})
            except Exception as exc:
                LOGGER.warning("Failed loading remote manifest from Drive: %s", exc)

        known_items: dict[str, Any] = manifest["items"]
        known_hashes: dict[str, Any] = manifest["hashes"]

        docs, errors = await discover_guidelines(client, settings)
        summary.discovered = len(docs)
        summary.errors.extend(errors)

        candidates: list[GuidelineDoc] = []
        for doc in docs:
            if doc.canonical_id in known_items:
                summary.skipped += 1
                continue
            # Only attempt items with a viable official OA channel
            can_oa = bool(doc.openalex_id and doc.has_openalex_pdf and settings.openalex_api_key)
            can_pmc = bool(doc.pmcid)
            if not (can_oa or can_pmc):
                summary.unavailable += 1
                continue
            candidates.append(doc)

        if settings.limit is not None:
            candidates = candidates[: settings.limit]

        if settings.dry_run:
            for doc in candidates:
                ch = "openalex_content" if (doc.openalex_id and doc.has_openalex_pdf and settings.openalex_api_key) else "pmc_s3"
                summary.dry_run_candidates.append(
                    SyncItemResult(doc=doc, status="dry_run", filename=doc.build_filename(), channel=ch)
                )
            return summary

        sem = asyncio.Semaphore(settings.max_concurrency)
        lock = asyncio.Lock()
        dirty = False

        async def process_one(doc: GuidelineDoc) -> None:
            nonlocal dirty
            filename = doc.build_filename()
            async with sem:
                if settings.request_delay_seconds > 0:
                    await asyncio.sleep(settings.request_delay_seconds)
                try:
                    downloaded = await download_guideline_pdf(client, doc, settings)
                    if downloaded is None:
                        async with lock:
                            summary.unavailable += 1
                        return
                    raw, channel = downloaded
                    digest = hashlib.sha256(raw).hexdigest()
                    async with lock:
                        if digest in known_hashes:
                            known_items[doc.canonical_id] = {
                                "org": doc.org,
                                "year": doc.year,
                                "doi": doc.doi,
                                "pmcid": doc.pmcid,
                                "title": doc.title,
                                "sha256": digest,
                                "filename": known_hashes[digest],
                                "synced_at": _now_iso(),
                            }
                            dirty = True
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
                                "source": "asco_esmo_guidelines",
                                "org": doc.org,
                                "year": str(doc.year),
                                "doi": doc.doi,
                                "pmcid": doc.pmcid,
                                "channel": channel,
                            },
                        )

                    item = SyncItemResult(
                        doc=doc,
                        status="uploaded",
                        filename=filename,
                        channel=channel,
                        drive_file_id=drive_file_id,
                        sha256=digest,
                        size_bytes=len(raw),
                    )
                    async with lock:
                        known_items[doc.canonical_id] = {
                            "org": doc.org,
                            "year": doc.year,
                            "doi": doc.doi,
                            "pmcid": doc.pmcid,
                            "openalex_id": doc.openalex_id,
                            "title": doc.title,
                            "journal": doc.journal,
                            "channel": channel,
                            "sha256": digest,
                            "filename": filename,
                            "drive_file_id": drive_file_id,
                            "synced_at": _now_iso(),
                        }
                        known_hashes[digest] = filename
                        dirty = True
                        summary.uploaded.append(item)
                except Exception as exc:
                    LOGGER.warning("Failed guideline %s (%s): %s", doc.org, doc.title[:60], exc)
                    async with lock:
                        summary.failed.append(SyncItemResult(doc=doc, status="failed", filename=filename, error=str(exc)))

        await asyncio.gather(*(process_one(doc) for doc in candidates))

        if dirty:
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
