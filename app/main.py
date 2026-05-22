"""Entrypoint: wire components, start the scheduler, run the Telegram bot loop."""
from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .brain import Brain
from .config import load_settings
from .detector import Detector
from .linkbuilder import LinkBuilder
from .notifier import Notifier
from .orchestrator import Orchestrator
from .store import Store


def build_orchestrator(settings, app: Application) -> Orchestrator:
    brain = Brain(settings.anthropic_api_key, settings.anthropic_model)
    store = Store()
    detector = Detector(settings.team_config, brain, settings, store)
    linkbuilder = LinkBuilder()
    notifier = Notifier(settings, app)
    return Orchestrator(settings, store, detector, linkbuilder, brain, notifier)


def main() -> None:
    settings = load_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log = logging.getLogger("giveaway-agent")

    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        raise SystemExit("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required")

    app = Application.builder().token(settings.telegram_bot_token).build()
    orch = build_orchestrator(settings, app)

    async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer()
        action, _, gid = query.data.partition(":")
        await orch.on_decision(gid, entered=(action == "entered"))

    async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if str(update.effective_chat.id) != str(settings.telegram_chat_id):
            return
        await orch.on_text_answer(update.message.text.strip())

    async def on_ping(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
        if str(update.effective_chat.id) != str(settings.telegram_chat_id):
            return
        await orch.notifier.send_text(orch.status_text())

    app.add_handler(CommandHandler(["ping", "status"], on_ping))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    async def post_init(application: Application) -> None:
        scheduler = AsyncIOScheduler()
        scheduler.add_job(
            orch.poll, "interval", minutes=settings.poll_interval_minutes,
            id="poll", next_run_time=None,
        )
        scheduler.start()
        await orch.resume()
        await orch.poll()  # run one poll immediately on startup
        log.info(
            "started for %s — polling every %d min",
            settings.display_name, settings.poll_interval_minutes,
        )
        try:
            await orch.notifier.send_text(orch.status_text())  # boot heartbeat
        except Exception:  # noqa: BLE001 - don't let a bad chat id crash startup
            log.exception("failed to send startup message")

    app.post_init = post_init
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
