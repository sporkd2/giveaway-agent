"""Telegram channel: send approval requests / questions, receive taps and replies."""
from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, settings, app: Application):
        self.settings = settings
        self.app = app
        self.chat_id = settings.telegram_chat_id

    async def send_text(self, text: str) -> int:
        msg = await self.app.bot.send_message(chat_id=self.chat_id, text=text)
        return msg.message_id

    async def _send_photo(self, path: str, caption: str, markup=None) -> int:
        try:
            with open(path, "rb") as fh:
                msg = await self.app.bot.send_photo(
                    chat_id=self.chat_id, photo=fh, caption=caption[:1024],
                    reply_markup=markup,
                )
            return msg.message_id
        except Exception as exc:  # noqa: BLE001 - fall back to text if photo fails
            log.warning("photo send failed (%s); sending text", exc)
            return await self.send_text(caption)

    async def send_handoff(self, gid: str, caption: str, screenshot: str) -> int:
        markup = InlineKeyboardMarkup(
            [[
                InlineKeyboardButton("✓ Entered", callback_data=f"entered:{gid}"),
                InlineKeyboardButton("Skip", callback_data=f"skip:{gid}"),
            ]]
        )
        return await self._send_photo(screenshot, caption, markup)

    async def ask_question(self, label: str, prompt: str) -> int:
        return await self.send_text(f"❓ {label}\n{prompt}\n\n(reply with your answer)")
