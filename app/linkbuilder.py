"""Read-only form analysis: serialize a form, plan values, build a prefilled link.

This module NEVER types into or submits a form. It loads the public page, reads the
field definitions, asks the brain to map your profile onto them, then constructs a
prefilled URL (where the form supports it) or a copy-paste value list. You open the
result and submit it yourself.
"""
from __future__ import annotations

import logging
from urllib.parse import urlencode, urljoin, urlparse, urlunparse

from playwright.async_api import Page, async_playwright

from .config import DATA_DIR

log = logging.getLogger(__name__)

SHOTS_DIR = DATA_DIR / "screenshots"

# JS that returns a stable, serializable description of the form's fields plus the
# owning <form> element's method/action, so we can decide how to build a prefill link.
_SERIALIZE_JS = r"""
() => {
  const out = [];
  const els = document.querySelectorAll('input, select, textarea');
  let i = 0;
  let formMethod = '', formAction = '';
  els.forEach((el) => {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'file'].includes(type)) return;
    let label = '';
    if (el.id) {
      const lab = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lab) label = lab.innerText.trim();
    }
    if (!label && el.closest('label')) label = el.closest('label').innerText.trim();
    if (!label) label = el.getAttribute('aria-label') || el.placeholder || el.name || '';
    const key = el.name || el.id || `field_${i}`;
    const field = {
      key, type, label: label.trim(),
      required: el.required || el.getAttribute('aria-required') === 'true',
    };
    if (el.tagName.toLowerCase() === 'select') {
      field.options = Array.from(el.options).map(o => o.value || o.text);
    }
    if (!formMethod && el.form) {
      formMethod = (el.form.method || 'get').toLowerCase();
      formAction = el.form.action || '';
    }
    out.push(field);
    i += 1;
  });
  return { fields: out, formMethod, formAction };
}
"""


def _is_google_form(url: str) -> bool:
    return "docs.google.com/forms" in url


def _build_google_prefill(form_url: str, fields: list[dict], values: dict) -> str:
    # Google Forms field names are already 'entry.NNN'; map our values straight through.
    params = {f["key"]: values[f["key"]]
              for f in fields
              if f["key"].startswith("entry.") and values.get(f["key"]) not in (None, "")}
    parsed = urlparse(form_url)
    base = urlunparse(parsed._replace(query="", fragment=""))
    if base.endswith("/viewform") is False and "/viewform" not in base:
        base = base.rstrip("/") + "/viewform"
    query = urlencode({"usp": "pp_url", **params})
    return f"{base}?{query}"


def _build_get_prefill(page_url: str, action: str, fields: list[dict], values: dict) -> str:
    params = {f["key"]: values[f["key"]]
              for f in fields if values.get(f["key"]) not in (None, "")}
    target = urljoin(page_url, action) if action else page_url
    parsed = urlparse(target)
    return urlunparse(parsed._replace(query=urlencode(params)))


class LinkBuilder:
    async def _serialize(self, page: Page) -> dict:
        return await page.evaluate(_SERIALIZE_JS)

    async def build(self, url: str, brain, profile: dict, learned: dict, gid: str) -> dict:
        """Read the form, plan values, and return a handoff dict. Never submits.

        Returns: {mode, link, values, questions, screenshot, fields}
          mode == "prefill": `link` opens the form with fields prefilled.
          mode == "handoff": `link` is the bare entry URL; fill `values` by hand.
        """
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        shot = SHOTS_DIR / f"{gid}.png"
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.goto(url, wait_until="networkidle", timeout=45000)
            meta = await self._serialize(page)
            await page.screenshot(path=str(shot), full_page=True)
            await browser.close()

        fields = meta.get("fields", [])
        plan = brain.plan_fill(fields, profile, learned)
        values = plan.get("values", {})
        questions = plan.get("questions", [])

        mode, link = self._choose_link(url, meta, fields, values)
        return {
            "mode": mode,
            "link": link,
            "values": values,
            "questions": questions,
            "screenshot": str(shot),
            "fields": fields,
            "form_method": meta.get("formMethod", ""),
            "form_action": meta.get("formAction", ""),
        }

    def rebuild_link(self, url: str, form_method: str, fields: list[dict], values: dict,
                     form_action: str = "") -> str:
        """Recompute a link after questions are answered (no browser needed)."""
        if _is_google_form(url):
            return _build_google_prefill(url, fields, values)
        if form_method == "get":
            return _build_get_prefill(url, form_action, fields, values)
        return url

    @staticmethod
    def _choose_link(url: str, meta: dict, fields: list[dict], values: dict):
        if _is_google_form(url):
            return "prefill", _build_google_prefill(url, fields, values)
        if meta.get("formMethod") == "get":
            return "prefill", _build_get_prefill(url, meta.get("formAction", ""), fields, values)
        return "handoff", url
