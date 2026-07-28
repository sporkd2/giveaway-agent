"""Claude brain — headless Claude Code on subscription auth (design §3).

The interface is SDK-shaped (prompt in, parsed JSON out, token usage
reported) so a later swap to the Anthropic API is a one-module change.

Modes:
  cli  — shells out to `claude -p ... --output-format json` (production).
         Requires CLAUDE_CODE_OAUTH_TOKEN in the environment.
  mock — deterministic fixture-driven responses for tests/dev.
"""
from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass, field

from .config import Config

log = logging.getLogger(__name__)


@dataclass
class BrainResult:
    data: dict | list | None
    tokens_used: int
    ok: bool
    error: str = ""


@dataclass
class Brain:
    cfg: Config
    # mock mode: queue of canned responses (dicts), popped per call
    mock_responses: list = field(default_factory=list)
    calls: int = 0
    tokens: int = 0

    # ---------- transport ----------

    def _run_cli(self, prompt: str, model: str | None = None) -> BrainResult:
        cmd = [
            self.cfg.claude_bin, "-p", prompt,
            "--model", model or self.cfg.claude_model,
            "--output-format", "json",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except FileNotFoundError:
            return BrainResult(None, 0, False, f"claude binary not found: {self.cfg.claude_bin}")
        except subprocess.TimeoutExpired:
            return BrainResult(None, 0, False, "claude call timed out (300s)")
        if proc.returncode != 0:
            return BrainResult(None, 0, False,
                               f"claude exited {proc.returncode}: {proc.stderr[:500]}")
        try:
            envelope = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return BrainResult(None, 0, False, f"unparseable CLI output: {proc.stdout[:200]}")
        # claude -p json envelope: {"result": "...", "usage": {...}, ...}
        text = envelope.get("result", "")
        usage = envelope.get("usage", {}) or {}
        tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
        data = _extract_json(text)
        if data is None:
            return BrainResult(None, tokens, False, f"no JSON in model reply: {text[:200]}")
        return BrainResult(data, tokens, True)

    def _call(self, prompt: str, model: str | None = None) -> BrainResult:
        self.calls += 1
        if self.cfg.brain_mode == "mock":
            data = self.mock_responses.pop(0) if self.mock_responses else {}
            res = BrainResult(data, tokens_used=1000, ok=True)
        else:
            res = self._run_cli(prompt, model)
        self.tokens += res.tokens_used
        return res

    # ---------- jobs ----------

    def match_titles(self, titles: list[dict], catalog: list[dict]) -> BrainResult:
        """Batch-match raw listing titles to catalog cards (§3 job 1).

        titles:  [{"id": <obs id>, "title": "..."}]
        catalog: [{"id": <card id>, "canonical_title": "..."}]
        Returns data = [{"id", "card_id" | null, "confidence", "outlier_reason" | null}]
        """
        prompt = (
            "You match raw sports-card listing titles to a catalog of canonical cards.\n"
            "Rules: a match must agree on player, year, set, card number, parallel and "
            "grade. Grades differ -> different card. If the title is a lot/multi-card "
            "sale, a reprint, a custom card, or a break, set card_id to null and give "
            "outlier_reason. If no catalog entry fits, card_id is null with reason "
            "'no_match'. Be conservative: when unsure between two catalog entries "
            "(e.g. Base vs Silver), pick the likelier one but set confidence below 0.7.\n\n"
            f"CATALOG:\n{json.dumps(catalog, ensure_ascii=False)}\n\n"
            f"TITLES:\n{json.dumps(titles, ensure_ascii=False)}\n\n"
            'Reply with ONLY a JSON array: [{"id": int, "card_id": int|null, '
            '"confidence": float 0..1, "outlier_reason": string|null}]'
        )
        return self._call(prompt)

    def normalize_import(self, raw_text: str) -> BrainResult:
        """Messy CSV/pasted purchase history -> structured rows (§3 job 3)."""
        prompt = (
            "Convert this messy sports-card purchase list into structured JSON. Each "
            "line is one acquisition. Extract what is there; never invent. Prices to "
            "cents (integer). If a line gives a total for multiple copies, keep the "
            "total and set quantity. If parallel or grade is ambiguous, flag it.\n\n"
            f"INPUT:\n{raw_text}\n\n"
            'Reply with ONLY a JSON array: [{"player": str, "year": str, '
            '"brand_set": str, "card_number": str|null, "parallel": str|null, '
            '"grade": str, "quantity": int, "cost_cents": int|null, '
            '"acquired_date": str|null, "source": str|null, '
            '"confidence": float 0..1, "question": str|null}]'
        )
        return self._call(prompt)

    def identify_card(self, description: str, answers: list[str] | None = None,
                      set_parallels: list[dict] | None = None) -> BrainResult:
        """Guided ID (§3b): description + prior answers -> candidates or questions."""
        prompt = (
            "You are a sports-card identification assistant for a non-expert. From the "
            "user's description (and any answers so far), identify the exact card. If "
            "several parallels remain possible, return up to 3 candidates with "
            "plain-English visual descriptions and a relative value tier "
            "(base/mid/chase), plus at most 2 SHORT visual questions a non-expert can "
            "answer (about shine, border color, serial stamps — never jargon). "
            "When confident, return one candidate and no questions.\n\n"
            f"DESCRIPTION: {description}\n"
            f"ANSWERS SO FAR: {json.dumps(answers or [])}\n"
            f"KNOWN PARALLELS FOR THIS SET: {json.dumps(set_parallels or [])}\n\n"
            'Reply with ONLY JSON: {"candidates": [{"player": str, "year": str, '
            '"brand_set": str, "card_number": str, "parallel": str, "grade": str, '
            '"visual": str, "tier": "base"|"mid"|"chase", "serial": int|null}], '
            '"questions": [str], "search_query": str}'
        )
        # ID quality matters more than cost here and calls are rare — use sonnet.
        return self._call(prompt, model="sonnet")

    def digest(self, summary_facts: dict) -> BrainResult:
        prompt = (
            "Write a 2-3 sentence friendly morning digest for a card collector from "
            f"these facts (no preamble): {json.dumps(summary_facts)}\n"
            'Reply with ONLY JSON: {"text": str}'
        )
        return self._call(prompt)


def _extract_json(text: str):
    """Model replies sometimes wrap JSON in fences or prose — dig it out."""
    text = text.strip()
    for candidate in (text,):
        try:
            return json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            pass
    # strip markdown fences
    if "```" in text:
        for chunk in text.split("```"):
            chunk = chunk.strip()
            if chunk.startswith("json"):
                chunk = chunk[4:].strip()
            try:
                return json.loads(chunk)
            except json.JSONDecodeError:
                continue
    # last resort: first [...] or {...} span
    for open_c, close_c in (("[", "]"), ("{", "}")):
        i, j = text.find(open_c), text.rfind(close_c)
        if 0 <= i < j:
            try:
                return json.loads(text[i:j + 1])
            except json.JSONDecodeError:
                continue
    return None
