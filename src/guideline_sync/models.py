from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field


def _slug(value: str, max_len: int = 72) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (value or "").strip()).strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned[:max_len].strip("_")


@dataclass(slots=True)
class GuidelineDoc:
    org: str  # ASCO | ESMO
    title: str
    year: int
    doi: str = ""
    pmcid: str = ""
    openalex_id: str = ""
    journal: str = ""
    pub_date: str = ""
    has_openalex_pdf: bool = False

    @property
    def canonical_id(self) -> str:
        if self.doi:
            return f"{self.org.lower()}:doi:{self.doi.lower()}"
        if self.pmcid:
            return f"{self.org.lower()}:pmc:{self.pmcid.upper()}"
        if self.openalex_id:
            return f"{self.org.lower()}:oa:{self.openalex_id}"
        return f"{self.org.lower()}:title:{hashlib.sha256(self.title.lower().encode()).hexdigest()[:16]}"

    def build_filename(self) -> str:
        key_src = self.doi or self.pmcid or self.openalex_id or self.title
        short_hash = hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:6]
        title_slug = _slug(self.title, 70) or "Clinical_Practice_Guideline"
        return f"{self.year}_{self.org}_Guideline_{title_slug}_{short_hash}.pdf"


@dataclass(slots=True)
class SyncItemResult:
    doc: GuidelineDoc
    status: str  # uploaded | dry_run | skipped | unavailable | failed
    filename: str = ""
    channel: str = ""  # openalex_content | pmc_s3
    drive_file_id: str = ""
    sha256: str = ""
    size_bytes: int = 0
    error: str = ""


@dataclass(slots=True)
class SyncSummary:
    discovered: int = 0
    skipped: int = 0
    unavailable: int = 0
    uploaded: list[SyncItemResult] = field(default_factory=list)
    dry_run_candidates: list[SyncItemResult] = field(default_factory=list)
    failed: list[SyncItemResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
