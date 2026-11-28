from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_csv(name: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return tuple(part.strip().lower() for part in raw.split(",") if part.strip())


@dataclass(slots=True)
class Settings:
    sources_file: Path = field(default_factory=lambda: Path("sources.yaml"))
    state_file: Path = field(default_factory=lambda: Path("data/manifest.json"))
    download_dir: Path | None = None
    include_sources: tuple[str, ...] = ()
    exclude_sources: tuple[str, ...] = ()
    include_types: tuple[str, ...] = ("poster", "oral", "presentation")
    min_year: int = 2025
    limit: int | None = None
    dry_run: bool = False
    request_delay_seconds: float = 1.0
    max_concurrency: int = 2
    # Google Drive sync
    gdrive_token_json: str = ""
    gdrive_token_file: str = ""
    gdrive_root_folder: str = "VeraMed_Library"
    gdrive_target_folder: str = "00_Inbox"
    gdrive_state_folder: str = ".pharma_congress_state"
    gdrive_sync_state: bool = True
    # Feishu notification
    feishu_webhook_url: str = ""
    feishu_secret: str = ""
    notify_on: str = "changes"  # always | changes | never
    notify_title: str = "药企顶会 Poster/PPT 自动更新（已同步至 Google Drive）"

    @classmethod
    def from_env(cls) -> "Settings":
        limit_raw = os.environ.get("PHARMA_LIMIT", "").strip()
        dl_raw = os.environ.get("PHARMA_DOWNLOAD_DIR", "").strip()
        return cls(
            sources_file=Path(os.environ.get("PHARMA_SOURCES_FILE", "sources.yaml")),
            state_file=Path(os.environ.get("PHARMA_STATE_FILE", "data/manifest.json")),
            download_dir=Path(dl_raw) if dl_raw else None,
            include_sources=_env_csv("PHARMA_SOURCES"),
            exclude_sources=_env_csv("PHARMA_EXCLUDE_SOURCES"),
            include_types=_env_csv("PHARMA_INCLUDE_TYPES", ("poster", "oral", "presentation")),
            min_year=int(os.environ.get("PHARMA_MIN_YEAR", "2025") or "2025"),
            limit=int(limit_raw) if limit_raw else None,
            dry_run=_env_bool("PHARMA_DRY_RUN", False),
            request_delay_seconds=float(os.environ.get("PHARMA_REQUEST_DELAY_SECONDS", "1.0")),
            max_concurrency=max(1, int(os.environ.get("PHARMA_MAX_CONCURRENCY", "2"))),
            gdrive_token_json=os.environ.get("GDRIVE_TOKEN_JSON", "").strip(),
            gdrive_token_file=os.environ.get("GDRIVE_TOKEN_FILE", "").strip(),
            gdrive_root_folder=os.environ.get("GDRIVE_ROOT_FOLDER", "VeraMed_Library").strip() or "VeraMed_Library",
            gdrive_target_folder=os.environ.get("GDRIVE_TARGET_FOLDER", "00_Inbox").strip() or "00_Inbox",
            gdrive_state_folder=os.environ.get("GDRIVE_STATE_FOLDER", ".pharma_congress_state").strip() or ".pharma_congress_state",
            gdrive_sync_state=_env_bool("GDRIVE_SYNC_STATE", True),
            feishu_webhook_url=os.environ.get("FEISHU_WEBHOOK_URL", "").strip() or os.environ.get("PHARMA_FEISHU_WEBHOOK_URL", "").strip(),
            feishu_secret=os.environ.get("FEISHU_SECRET", "").strip() or os.environ.get("PHARMA_FEISHU_SECRET", "").strip(),
            notify_on=(os.environ.get("PHARMA_NOTIFY_ON", "changes").strip().lower() or "changes"),
            notify_title=os.environ.get("PHARMA_NOTIFY_TITLE", "药企顶会 Poster/PPT 自动更新（已同步至 Google Drive）").strip(),
        )

    @property
    def gdrive_enabled(self) -> bool:
        return bool(self.gdrive_token_json or self.gdrive_token_file)
