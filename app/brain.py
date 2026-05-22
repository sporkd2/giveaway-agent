"""Claude-backed reasoning: find giveaways in page text, plan how to fill a form."""
from __future__ import annotations

import json
import logging
from typing import Optional

from anthropic import Anthropic

log = logging.getLogger(__name__)

_EXTRACT_SYSTEM = (
    "You analyze the visible text of a sports-team web page and identify active "
    "giveaways or sweepstakes a fan can enter. Only count promotions that have an "
    "enterable entry (a form, an 'enter to win' link, etc.) — not stadium-day "
    "promo items handed out at the gate. Respond with JSON only."
)

_FILL_SYSTEM = (
    "You map a person's profile onto the fields of a web entry form. For each form "
    "field, choose a value from the profile or learned answers. If you cannot fill a "
    "field confidently (ambiguous, personal preference, or missing data), DO NOT guess "
    "— add it to 'questions' so a human can answer. Respond with JSON only."
)


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object in model response: {text[:200]!r}")
    return json.loads(text[start : end + 1])


class Brain:
    def __init__(self, api_key: str, model: str):
        self.client = Anthropic(api_key=api_key)
        self.model = model

    def _ask(self, system: str, user: str, max_tokens: int = 2048) -> dict:
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
        )
        return _extract_json(resp.content[0].text)

    def find_giveaways(self, page_url: str, page_text: str, keywords: list[str]) -> list[dict]:
        """Return [{title, entry_url}] for giveaways found on the page."""
        user = (
            f"Page URL: {page_url}\n"
            f"Keywords that hint at a giveaway: {', '.join(keywords)}\n\n"
            "Respond with JSON: {\"giveaways\": [{\"title\": str, \"entry_url\": str}]}. "
            "entry_url must be absolute; if the entry is on this page itself, use the page URL.\n\n"
            f"PAGE TEXT:\n{page_text[:12000]}"
        )
        try:
            data = self._ask(_EXTRACT_SYSTEM, user)
            return data.get("giveaways", [])
        except Exception as exc:  # noqa: BLE001 - degrade gracefully on a bad poll
            log.warning("find_giveaways failed for %s: %s", page_url, exc)
            return []

    def plan_fill(self, form_fields: list[dict], profile: dict, learned: dict) -> dict:
        """Return {"values": {field_key: value}, "questions": [{field_key,label,prompt}]}."""
        user = (
            "PROFILE (known facts about the entrant):\n"
            f"{json.dumps(profile, indent=2)}\n\n"
            "LEARNED ANSWERS (previously confirmed by the human, keyed by field):\n"
            f"{json.dumps(learned, indent=2)}\n\n"
            "FORM FIELDS:\n"
            f"{json.dumps(form_fields, indent=2)}\n\n"
            "Respond with JSON: {\"values\": {field_key: value}, "
            "\"questions\": [{\"field_key\": str, \"label\": str, \"prompt\": str}]}. "
            "field_key must match the 'key' of a form field. Put confidently-fillable "
            "fields in values; everything uncertain in questions."
        )
        return self._ask(_FILL_SYSTEM, user)
