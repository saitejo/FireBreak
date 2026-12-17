"""Outbound alerts: Band AI room messages (and an optional generic webhook).

Alerts are rate-limited per workspace and threat class so an attack burst produces one
useful message, not a flood. Delivery never blocks a guard decision.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from backend.config import get_settings

log = logging.getLogger("firebreak.alerts")
SEV_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}


class Alerter:
    def __init__(self) -> None:
        self.s = get_settings()
        self._last: dict[str, float] = {}
        self.sent: list[dict[str, Any]] = []
        self._band = None
        if self.s.band_enabled:
            try:
                from band.client.rest import AsyncRestClient

                self._band = AsyncRestClient(api_key=self.s.BAND_API_KEY)
            except Exception as exc:  # pragma: no cover
                log.warning("Band SDK unavailable: %s", exc)

    @property
    def channels(self) -> list[str]:
        return (["band"] if self._band else []) + (["webhook"] if self.s.ALERT_WEBHOOK_URL else [])

    def should_send(self, key: str, severity: str, window_s: float = 30.0) -> bool:
        if SEV_RANK.get(severity, 2) < SEV_RANK.get(self.s.BAND_MIN_SEVERITY, 2):
            return False
        now = time.time()
        if now - self._last.get(key, 0) < window_s:
            return False
        self._last[key] = now
        return True

    async def send(self, title: str, body: str, severity: str = "high", link: str | None = None) -> None:
        text = f"🔥 Firebreak [{severity.upper()}] {title}\n{body}" + (f"\n{link}" if link else "")
        record = {"ts": time.time(), "title": title, "severity": severity, "channels": [], "body": body[:300]}
        if self._band:
            try:
                from band.client.rest import DEFAULT_REQUEST_OPTIONS, ChatMessageRequest

                mentions = [{"handle": self.s.BAND_ALERT_HANDLE}] if self.s.BAND_ALERT_HANDLE else []
                content = (f"@{self.s.BAND_ALERT_HANDLE} " if self.s.BAND_ALERT_HANDLE else "") + text
                await self._band.agent_api_messages.create_agent_chat_message(
                    chat_id=self.s.BAND_ROOM_ID,
                    message=ChatMessageRequest(content=content, mentions=mentions),
                    request_options=DEFAULT_REQUEST_OPTIONS,
                )
                record["channels"].append("band")
            except Exception as exc:
                log.warning("Band alert failed: %s", exc)
        if self.s.ALERT_WEBHOOK_URL:
            try:
                async with httpx.AsyncClient(timeout=5) as client:
                    await client.post(self.s.ALERT_WEBHOOK_URL, json={"text": text})
                record["channels"].append("webhook")
            except Exception as exc:
                log.warning("Webhook alert failed: %s", exc)
        self.sent = (self.sent + [record])[-100:]

    def fire(self, loop: asyncio.AbstractEventLoop | None, *args: Any, **kwargs: Any) -> None:
        """Schedule an alert from any thread."""
        if loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self.send(*args, **kwargs), loop)
        except RuntimeError:
            pass
