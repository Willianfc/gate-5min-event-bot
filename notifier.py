"""Alertas Telegram: entradas, liquidacoes e kill switch."""

import logging

from curl_cffi.requests import AsyncSession

from config import SETTINGS

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self):
        self.enabled = bool(SETTINGS.telegram_token and SETTINGS.telegram_chat_id)
        self.http = AsyncSession(impersonate="chrome") if self.enabled else None
        if not self.enabled:
            log.info("Telegram desativado (token/chat_id ausentes)")

    async def send(self, text: str):
        if not self.enabled:
            return
        try:
            await self.http.post(
                f"https://api.telegram.org/bot{SETTINGS.telegram_token}/sendMessage",
                json={"chat_id": SETTINGS.telegram_chat_id, "text": text},
                timeout=10)
        except Exception as exc:
            log.warning("telegram falhou: %s", exc)

    async def close(self):
        if self.http:
            await self.http.close()
