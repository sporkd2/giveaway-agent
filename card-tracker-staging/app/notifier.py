"""Telegram digest — fire-and-forget, never blocks the pipeline."""
from __future__ import annotations

import logging

import httpx

from .config import Config

log = logging.getLogger(__name__)


def make_notifier(cfg: Config):
    """Returns callable(text) or None when Telegram isn't configured."""
    if not (cfg.telegram_token and cfg.telegram_chat_id):
        return None

    def send(text: str) -> None:
        try:
            httpx.post(
                f"https://api.telegram.org/bot{cfg.telegram_token}/sendMessage",
                json={"chat_id": cfg.telegram_chat_id, "text": text},
                timeout=20,
            )
        except Exception as exc:
            log.warning("telegram send failed: %s", exc)

    return send
