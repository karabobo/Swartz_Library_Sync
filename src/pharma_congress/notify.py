from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from collections import defaultdict

import httpx

from .config import Settings
from .models import SyncSummary

LOGGER = logging.getLogger(__name__)


def _feishu_sign(timestamp: str, secret: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}".encode("utf-8")
    digest = hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def build_feishu_card(settings: Settings, summary: SyncSummary) -> dict:
    has_changes = bool(summary.uploaded)
    has_errors = bool(summary.failed or summary.source_errors)
    template = "green" if (has_changes and not has_errors) else ("orange" if has_errors else "blue")

    lines = [
        f"**巡检药企**：{summary.sources_scanned} 家  |  **发现公开材料**：{summary.discovered} 份",
        f"**本次新增入库**：{len(summary.uploaded)} 份  |  **已有跳过**：{summary.skipped} 份  |  **失败**：{len(summary.failed)} 份",
    ]
    if summary.uploaded:
        lines.append("\n**新增会议材料（按药企分组）**")
        by_company: dict[str, list] = defaultdict(list)
        for item in summary.uploaded:
            by_company[item.doc.company].append(item)
        shown = 0
        for company, items in sorted(by_company.items()):
            lines.append(f"- **{company}**（{len(items)} 份）")
            for item in items[:6]:
                tag = " ".join(p for p in (item.doc.year, item.doc.congress, item.doc.doc_type.upper()) if p)
                lines.append(f"  · [{tag}] {item.doc.title[:90]}")
                shown += 1
            if len(items) > 6:
                lines.append(f"  · … 其余 {len(items) - 6} 份已同步至 Google Drive `{settings.gdrive_target_folder}`")
            if shown >= 25:
                break

    if summary.source_errors:
        lines.append("\n**站点告警**")
        for err in summary.source_errors[:6]:
            lines.append(f"- {err[:140]}")

    if summary.failed:
        lines.append("\n**下载/上传失败**")
        for item in summary.failed[:5]:
            lines.append(f"- {item.doc.company} | {item.doc.title[:60]}: {item.error[:80]}")

    payload: dict = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": settings.notify_title},
                "template": template,
            },
            "elements": [
                {"tag": "markdown", "content": "\n".join(lines)},
            ],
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
    should_send = (
        settings.notify_on == "always"
        or bool(summary.uploaded)
        or bool(summary.failed)
        or bool(summary.source_errors)
    )
    if not should_send:
        return False

    payload = build_feishu_card(settings, summary)
    resp = await client.post(settings.feishu_webhook_url, json=payload, timeout=20.0)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code", 0) != 0:
        LOGGER.warning("Feishu webhook returned error: %s", data)
        return False
    return True
