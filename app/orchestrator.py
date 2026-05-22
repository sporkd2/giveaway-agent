"""High-level flow (posture B): detect -> build prefilled link -> ask questions ->
hand off to you -> track. The agent never submits a form."""
from __future__ import annotations

import asyncio
import logging
import time

from .detector import Detector
from .linkbuilder import LinkBuilder
from .models import Giveaway
from .notifier import Notifier
from .store import Store

log = logging.getLogger(__name__)


def _norm(label: str) -> str:
    return " ".join(label.lower().split())


def _handoff_caption(entry: dict) -> str:
    mode = entry.get("mode")
    values = entry.get("fill_plan") or {}
    lines = [f"🎟️ {entry['title']}"]
    if mode == "prefill":
        lines += [
            "",
            "Tap to open the form with your details prefilled — review, then submit it yourself:",
            entry.get("link") or entry["url"],
        ]
    else:
        lines += [
            "",
            "Open the entry form and fill it in yourself:",
            entry.get("link") or entry["url"],
            "",
            "Suggested values:",
        ]
        for k, v in values.items():
            lines.append(f"  • {k}: {v}")
    lines.append("\nMark ✓ Entered once you've submitted, or Skip.")
    return "\n".join(lines)


class Orchestrator:
    def __init__(self, settings, store: Store, detector: Detector,
                 linkbuilder: LinkBuilder, brain, notifier: Notifier):
        self.settings = settings
        self.store = store
        self.detector = detector
        self.linkbuilder = linkbuilder
        self.brain = brain
        self.notifier = notifier
        self.last_poll: float | None = None

    # --- scheduled poll -------------------------------------------------
    async def poll(self) -> None:
        log.info("polling sources for %s", self.settings.display_name)
        new = await asyncio.to_thread(self.detector.find_new)
        self.last_poll = time.time()
        for g in new:
            self.store.create_pending(g.id, g.title, g.url)
            await self.begin_entry(g)

    # --- liveness / status ---------------------------------------------
    def status_text(self) -> str:
        if self.last_poll is None:
            last = "not yet"
        else:
            last = f"{int(time.time() - self.last_poll)}s ago"
        n_urls = len(self.settings.team_config.get("website", {}).get("urls", []))
        counts = self.store.status_counts()
        counts_str = ", ".join(f"{k}={v}" for k, v in counts.items()) or "none yet"
        return (
            f"✅ giveaway-agent is up for {self.settings.display_name}\n"
            f"watching {n_urls} page(s), polling every "
            f"{self.settings.poll_interval_minutes} min\n"
            f"last poll: {last}\n"
            f"seen giveaways: {self.store.count_seen()}\n"
            f"entries: {counts_str}"
        )

    # --- per-giveaway lifecycle ----------------------------------------
    async def begin_entry(self, g: Giveaway) -> None:
        learned = self.store.all_field_answers()
        try:
            build = await self.linkbuilder.build(
                g.url, self.brain, self.settings.profile, learned, g.id
            )
        except Exception as exc:  # noqa: BLE001 - report, don't crash the poll
            log.exception("link build failed for %s", g.id)
            await self.notifier.send_text(f"⚠️ Couldn't analyze entry for {g.title}: {exc}")
            self.store.update_pending(g.id, status="SKIPPED",
                                      result={"error": str(exc)})
            return

        self.store.update_pending(
            g.id, fill_plan=build["values"], questions=build["questions"],
            fields=build["fields"], screenshot=build["screenshot"],
            mode=build["mode"], link=build["link"],
            form_method=build["form_method"], form_action=build["form_action"],
        )
        if build["questions"]:
            self.store.update_pending(g.id, status="QUESTIONING")
            await self._ask_next(g.id)
        else:
            await self._send_handoff(g.id)

    async def _ask_next(self, gid: str) -> None:
        entry = self.store.get_pending(gid)
        questions = entry.get("questions") or []
        if not questions:
            await self._send_handoff(gid)
            return
        q = questions[0]
        await self.notifier.ask_question(q.get("label", q["field_key"]), q.get("prompt", ""))

    async def _send_handoff(self, gid: str) -> None:
        entry = self.store.get_pending(gid)
        # rebuild the link from final values (they may have changed via answers)
        link = self.linkbuilder.rebuild_link(
            entry["url"], entry.get("form_method") or "", entry.get("fields") or [],
            entry.get("fill_plan") or {}, entry.get("form_action") or "",
        )
        self.store.update_pending(gid, link=link, status="READY")
        entry = self.store.get_pending(gid)
        caption = _handoff_caption(entry)
        msg_id = await self.notifier.send_handoff(gid, caption, entry["screenshot"])
        self.store.update_pending(gid, status="SENT", chat_message_id=msg_id)

    # --- inbound events from Telegram ----------------------------------
    async def on_text_answer(self, text: str) -> None:
        questioning = sorted(
            self.store.entries_in_status("QUESTIONING"), key=lambda e: e["created_at"]
        )
        if not questioning:
            await self.notifier.send_text("No question is open right now.")
            return
        entry = questioning[0]
        questions = entry.get("questions") or []
        q = questions.pop(0)
        values = entry.get("fill_plan") or {}
        values[q["field_key"]] = text
        self.store.set_field_answer(_norm(q.get("label", q["field_key"])), text)
        self.store.update_pending(entry["giveaway_id"], fill_plan=values, questions=questions)
        if questions:
            await self._ask_next(entry["giveaway_id"])
        else:
            await self._send_handoff(entry["giveaway_id"])

    async def on_decision(self, gid: str, entered: bool) -> None:
        entry = self.store.get_pending(gid)
        if entry is None:
            return
        self.store.update_pending(gid, status="ENTERED" if entered else "SKIPPED")
        await self.notifier.send_text(
            (f"✓ Marked entered: {entry['title']}" if entered
             else f"Skipped: {entry['title']}")
        )

    # --- restart recovery ----------------------------------------------
    async def resume(self) -> None:
        for entry in self.store.entries_in_status("QUESTIONING"):
            await self._ask_next(entry["giveaway_id"])
        for entry in self.store.entries_in_status("READY"):
            await self._send_handoff(entry["giveaway_id"])
