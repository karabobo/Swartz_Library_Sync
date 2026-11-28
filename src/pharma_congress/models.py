from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass(slots=True)
class SourceSpec:
    id: str
    company: str
    company_zh: str
    adapter: str
    url: str
    enabled: bool = True
    notes: str = ""
    extra: dict = field(default_factory=dict)


@dataclass(slots=True)
class CongressDocument:
    source_id: str
    company: str
    title: str
    url: str
    source_page: str
    congress: str = ""
    year: str = ""
    doc_type: str = "poster"  # poster | oral | presentation | abstract | publication
    external_id: str = ""

    @property
    def doc_id(self) -> str:
        key = self.external_id or self.url
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
        return f"{self.source_id}:{digest}"


@dataclass(slots=True)
class SyncItemResult:
    doc: CongressDocument
    status: str  # uploaded | dry_run | skipped_existing | skipped_duplicate_hash | failed
    filename: str = ""
    drive_file_id: str = ""
    sha256: str = ""
    size_bytes: int = 0
    error: str = ""


@dataclass(slots=True)
class SyncSummary:
    sources_scanned: int = 0
    source_errors: list[str] = field(default_factory=list)
    discovered: int = 0
    filtered_out: int = 0
    uploaded: list[SyncItemResult] = field(default_factory=list)
    dry_run_candidates: list[SyncItemResult] = field(default_factory=list)
    skipped: int = 0
    failed: list[SyncItemResult] = field(default_factory=list)
