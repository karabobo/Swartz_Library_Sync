from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx

from .config import Settings

LOGGER = logging.getLogger(__name__)
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"
TOKEN_URI_DEFAULT = "https://oauth2.googleapis.com/token"


def _escape_q(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def sanitize_app_properties(props: dict[str, Any] | None) -> dict[str, str]:
    """Clamp key+value UTF-8 byte lengths under Google Drive's 124-byte limit."""
    out: dict[str, str] = {}
    for k, v in (props or {}).items():
        if v is None:
            continue
        key = str(k).strip()
        val = str(v).strip()
        if not key or not val:
            continue
        kb = key.encode("utf-8")
        budget = 115 - len(kb)
        if budget <= 0:
            continue
        vb = val.encode("utf-8")
        if len(vb) > budget:
            val = vb[:budget].decode("utf-8", errors="ignore").rstrip()
        if val:
            out[key] = val
    return out


def load_token_payload(settings: Settings) -> dict[str, Any]:
    if settings.gdrive_token_json:
        return json.loads(settings.gdrive_token_json)
    if settings.gdrive_token_file:
        path = Path(settings.gdrive_token_file).expanduser()
        return json.loads(path.read_text(encoding="utf-8"))
    raise ValueError("Google Drive token is not configured.")


class GoogleDriveSync:
    """Lightweight async Google Drive v3 client using OAuth 2.0 refresh token and httpx."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._token_data = load_token_payload(settings)
        self._access_token: str = str(self._token_data.get("token") or "")
        self._folder_cache: dict[tuple[str, str], str] = {}
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=20.0),
            follow_redirects=True,
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> "GoogleDriveSync":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    async def _refresh_access_token(self) -> str:
        token_uri = self._token_data.get("token_uri") or TOKEN_URI_DEFAULT
        payload = {
            "client_id": self._token_data["client_id"],
            "client_secret": self._token_data["client_secret"],
            "refresh_token": self._token_data["refresh_token"],
            "grant_type": "refresh_token",
        }
        resp = await self._client.post(token_uri, data=payload)
        resp.raise_for_status()
        data = resp.json()
        self._access_token = data["access_token"]
        return self._access_token

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if not self._access_token:
            await self._refresh_access_token()
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["Authorization"] = f"Bearer {self._access_token}"
        resp = await self._client.request(method, url, headers=headers, **kwargs)
        if resp.status_code == 401:
            await self._refresh_access_token()
            headers["Authorization"] = f"Bearer {self._access_token}"
            resp = await self._client.request(method, url, headers=headers, **kwargs)
        resp.raise_for_status()
        return resp

    async def ensure_folder(self, name: str, parent_id: str | None = None) -> str:
        cache_key = (parent_id or "root", name)
        if cache_key in self._folder_cache:
            return self._folder_cache[cache_key]

        clauses = [
            f"name = '{_escape_q(name)}'",
            f"mimeType = '{FOLDER_MIME}'",
            "trashed = false",
        ]
        if parent_id:
            clauses.append(f"'{_escape_q(parent_id)}' in parents")
        else:
            clauses.append("'root' in parents")

        resp = await self._request(
            "GET",
            DRIVE_FILES_URL,
            params={"q": " and ".join(clauses), "fields": "files(id,name)", "pageSize": 5},
        )
        files = resp.json().get("files") or []
        if files:
            folder_id = files[0]["id"]
            self._folder_cache[cache_key] = folder_id
            return folder_id

        meta: dict[str, Any] = {"name": name, "mimeType": FOLDER_MIME}
        if parent_id:
            meta["parents"] = [parent_id]
        created = await self._request("POST", DRIVE_FILES_URL, params={"fields": "id"}, json=meta)
        folder_id = created.json()["id"]
        self._folder_cache[cache_key] = folder_id
        return folder_id

    async def ensure_path(self, rel_path: str) -> str:
        root_id = await self.ensure_folder(self.settings.gdrive_root_folder, parent_id=None)
        parent = root_id
        for part in [p.strip() for p in rel_path.strip("/").split("/") if p.strip()]:
            parent = await self.ensure_folder(part, parent_id=parent)
        return parent

    async def find_file(self, name: str, parent_id: str) -> dict[str, Any] | None:
        q = (
            f"name = '{_escape_q(name)}' and '{_escape_q(parent_id)}' in parents "
            "and trashed = false"
        )
        resp = await self._request(
            "GET",
            DRIVE_FILES_URL,
            params={"q": q, "fields": "files(id,name,size,md5Checksum)", "pageSize": 5},
        )
        files = resp.json().get("files") or []
        return files[0] if files else None

    async def upload_bytes(
        self,
        folder_path: str,
        filename: str,
        content: bytes,
        mime_type: str = "application/pdf",
        app_properties: dict[str, Any] | None = None,
        overwrite_existing: bool = True,
    ) -> str:
        parent_id = await self.ensure_path(folder_path)
        existing = await self.find_file(filename, parent_id) if overwrite_existing else None

        metadata: dict[str, Any] = {"name": filename, "mimeType": mime_type}
        clean_props = sanitize_app_properties(app_properties)
        if clean_props:
            metadata["appProperties"] = clean_props
        if not existing:
            metadata["parents"] = [parent_id]

        boundary = "===veramed_congress_boundary==="
        body = (
            f"--{boundary}\r\n"
            "Content-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(metadata, ensure_ascii=False)}\r\n"
            f"--{boundary}\r\n"
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")

        headers = {"Content-Type": f"multipart/related; boundary={boundary}"}
        if existing:
            url = f"{DRIVE_UPLOAD_URL}/{existing['id']}"
            resp = await self._request(
                "PATCH",
                url,
                params={"uploadType": "multipart", "fields": "id"},
                headers=headers,
                content=body,
            )
        else:
            resp = await self._request(
                "POST",
                DRIVE_UPLOAD_URL,
                params={"uploadType": "multipart", "fields": "id"},
                headers=headers,
                content=body,
            )
        return resp.json()["id"]

    async def download_state_json(self, filename: str = "manifest.json") -> dict[str, Any] | None:
        parent_id = await self.ensure_path(self.settings.gdrive_state_folder)
        existing = await self.find_file(filename, parent_id)
        if not existing:
            return None
        resp = await self._request("GET", f"{DRIVE_FILES_URL}/{existing['id']}", params={"alt": "media"})
        return json.loads(resp.text)

    async def upload_state_json(self, payload: dict[str, Any], filename: str = "manifest.json") -> str:
        raw = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        return await self.upload_bytes(
            self.settings.gdrive_state_folder,
            filename,
            raw,
            mime_type="application/json",
            overwrite_existing=True,
        )
