from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_orgs(name: str, default: tuple[str, ...] = ("ASCO", "ESMO")) -> tuple[str, ...]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return tuple(part.strip().upper() for part in raw.split(",") if part.strip())


@dataclass(slots=True)
class Settings:
    orgs: tuple[str, ...] = ("ASCO", "ESMO")
    min_year: int = 2023
    limit: int | None = None
    dry_run: bool = False
    state_file: Path = field(default_factory=lambda: Path("data/manifest.json"))
    download_dir: Path | None = None
    request_delay_seconds: float = 0.6
    max_concurrency: int = 3
    openalex_api_key: str = ""
    contact_email: str = "veramed@example.org"
    # Google Drive sync
    gdrive_token_json: str = ""
    gdrive_token_file: str = ""
    gdrive_root_folder: str = "VeraMed_Library"
    gdrive_target_folder: str = "00_Inbox"
    gdrive_state_folder: str = ".asco_esmo_state"
    gdrive_sync_state: bool = True
    # Feishu notification
    feishu_webhook_url: str = ""
    feishu_secret: str = ""
    notify_on: str = "changes"
    notify_title: str = "ASCO / ESMO 指南自动更新（已同步至 Google Drive）"

    @classmethod
    def from_env(cls) -> "Settings":
        limit_raw = os.environ.get("GUIDELINE_LIMIT", "").strip()
        dl_raw = os.environ.get("GUIDELINE_DOWNLOAD_DIR", "").strip()
        oa_key = (
            os.environ.get("OPENALEX_API_KEY", "").strip()
            or os.environ.get("VERAMED_OPENALEX_API_KEY", "").strip()
        )
        return cls(
            orgs=_env_orgs("GUIDELINE_ORGS", ("ASCO", "ESMO")),
            min_year=int(os.environ.get("GUIDELINE_MIN_YEAR", "2023") or "2023"),
            limit=int(limit_raw) if limit_raw else None,
            dry_run=_env_bool("GUIDELINE_DRY_RUN", False),
            state_file=Path(os.environ.get("GUIDELINE_STATE_FILE", "data/manifest.json")),
            download_dir=Path(dl_raw) if dl_raw else None,
            request_delay_seconds=float(os.environ.get("GUIDELINE_REQUEST_DELAY_SECONDS", "0.6")),
            max_concurrency=max(1, int(os.environ.get("GUIDELINE_MAX_CONCURRENCY", "3"))),
            openalex_api_key=oa_key,
            contact_email=os.environ.get("VERAMED_CONTACT_EMAIL", "veramed@example.org").strip(),
            gdrive_token_json=os.environ.get("GDRIVE_TOKEN_JSON", "").strip(),
            gdrive_token_file=os.environ.get("GDRIVE_TOKEN_FILE", "").strip(),
            gdrive_root_folder=os.environ.get("GDRIVE_ROOT_FOLDER", "VeraMed_Library").strip() or "VeraMed_Library",
            gdrive_target_folder=os.environ.get("GDRIVE_TARGET_FOLDER", "00_Inbox").strip() or "00_Inbox",
            gdrive_state_folder=os.environ.get("GDRIVE_STATE_FOLDER", ".asco_esmo_state").strip() or ".asco_esmo_state",
            gdrive_sync_state=_env_bool("GDRIVE_SYNC_STATE", True),
            feishu_webhook_url=os.environ.get("FEISHU_WEBHOOK_URL", "").strip(),
            feishu_secret=os.environ.get("FEISHU_SECRET", "").strip(),
            notify_on=(os.environ.get("GUIDELINE_NOTIFY_ON", "changes").strip().lower() or "changes"),
            notify_title=os.environ.get("GUIDELINE_NOTIFY_TITLE", "ASCO / ESMO 指南自动更新（已同步至 Google Drive）").strip(),
        )

    @property
    def gdrive_enabled(self) -> bool:
        return bool(self.gdrive_token_json or self.gdrive_token_file)
