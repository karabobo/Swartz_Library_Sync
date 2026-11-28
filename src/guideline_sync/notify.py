from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time

import httpx

from .config import Settings
from .models import SyncSummary

LOGGER = logging.getLogger(__name__)


def _feishu_sign(timestamp: str, secret: str) -> str:
    digest = hmac.new(f"{timestamp}\n{secret}".encode("utf-8"), digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def build_feishu_card(settings: Settings, summary: SyncSummary) -> dict:
    has_changes = bool(summary.uploaded)
    has_errors = bool(summary.failed or summary.errors)
    template = "green" if (has_changes and not has_errors) else ("orange" if has_errors else "blue")

    lines = [
        f"**发现指南**：{summary.discovered} 篇  |  **本次新增入库**：{len(summary.uploaded)} 篇  |  **已有跳过**：{summary.skipped} 篇",
        f"**暂未开放 PDF**：{summary.unavailable} 篇  |  **失败**：{len(summary.failed)} 篇",
    ]
    if summary.uploaded:
        lines.append("\n**新增指南列表**")
        for item in summary.uploaded[:20]:
            d = item.doc
            lines.append(f"- **[{d.org} {d.year}]** {d.title[:95]}")
        if len(summary.uploaded) > 20:
            lines.append(f"- … 其余 {len(summary.uploaded) - 20} 篇已同步至 Google Drive `{settings.gdrive_target_folder}`")

    if summary.errors:
        lines.append("\n**检索告警**")
        for err in summary.errors[:5]:
            lines.append(f"- {err[:140]}")

    payload: dict = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": settings.notify_title},
                "template": template,
            },
            "elements": [{"tag": "markdown", "content": "\n".join(lines)}],
        },
    }
    if settings.feishu_secret:
        ts = str(int(time.time()))
        payload["timestamp"] = ts
        payload["sign"] = _feishu_sign(ts, settings.feishu_secret)
    return payload


async def send_feishu_notification(settings: Settings, summary: SyncSummary, client: httpx.AsyncClient) -> bool:
    if not settings.feishu_webhook_url or settings.notify_on == "never":
        return False
    if settings.notify_on != "always" and not (summary.uploaded or summary.failed or summary.errors):
        return False
    resp = await client.post(settings.feishu_webhook_url, json=build_feishu_card(settings, summary), timeout=20.0)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code", 0) != 0:
        LOGGER.warning("Feishu webhook returned error: %s", data)
        return False
    return True
