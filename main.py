"""Entry point: python main.py (long polling, or webhook when WEBHOOK_URL is set)."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import UTC, datetime

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, ErrorEvent

from bot import commands, flow
from bot.context import App
from bot.jobs import JobQueue, RateLimiter
from bot.middlewares import LangMiddleware, RetryAfterMiddleware
from config import Settings, load_settings
from locales import pick_lang, t
from storage.db import SettingsRepo
from storage.tempfiles import TempStore

log = logging.getLogger("stitchbot")

_STD_ATTRS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """One JSON object per line on stdout. Only technical ids, never user content."""

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        out.update({k: v for k, v in vars(record).items() if k not in _STD_ATTRS})
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False, default=str)


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)


async def on_error(event: ErrorEvent) -> bool:
    """Unhandled exceptions: log them, tell the user something neutral."""
    log.exception("unhandled error", exc_info=event.exception)
    upd = event.update
    target = upd.message or (upd.callback_query.message if upd.callback_query else None)
    user = (
        upd.message.from_user
        if upd.message
        else (upd.callback_query.from_user if upd.callback_query else None)
    )
    if target is not None:
        try:
            await target.answer(t(pick_lang(user.language_code if user else None), "err_internal"))
        except Exception:
            pass
    return True


BOT_COMMANDS = (
    "start",
    "help",
    "settings",
    "palette",
    "language",
    "cancel",
    "privacy",
    "delete_my_data",
)


async def set_commands(bot: Bot) -> None:
    for lang in ("ru", "en"):
        await bot.set_my_commands(
            [BotCommand(command=c, description=t(lang, f"cmd_{c}")) for c in BOT_COMMANDS],
            language_code=lang,
        )


def build(settings: Settings) -> tuple[Bot, Dispatcher, App]:
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(RetryAfterMiddleware())
    app = App(
        settings=settings,
        repo=SettingsRepo(settings.db_path),
        temp=TempStore(settings.temp_dir, settings.temp_ttl_min),
        jobs=JobQueue(settings.workers, settings.job_timeout_sec, settings.max_queue),
        limiter=RateLimiter(settings.rate_limit_per_min),
        preview_limiter=RateLimiter(settings.rate_limit_per_min * 3),
    )
    dp = Dispatcher(app=app)
    lang_mw = LangMiddleware()
    dp.message.outer_middleware(lang_mw)
    dp.callback_query.outer_middleware(lang_mw)
    dp.include_routers(commands.router, flow.router)
    dp.errors.register(on_error)
    return bot, dp, app


async def run() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    bot, dp, app = build(settings)
    await app.repo.open()
    cleanup = asyncio.create_task(app.temp.run_cleanup_loop())
    try:
        await set_commands(bot)
        if settings.webhook_url:
            await _run_webhook(bot, dp, settings)
        else:
            await bot.delete_webhook(drop_pending_updates=False)
            log.info("starting long polling", extra={"workers": settings.workers})
            await dp.start_polling(bot, handle_signals=True)
    finally:  # graceful shutdown
        cleanup.cancel()
        app.jobs.shutdown()
        await app.repo.close()
        await bot.session.close()
        log.info("stopped")


async def _run_webhook(bot: Bot, dp: Dispatcher, s: Settings) -> None:
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
    from aiohttp import web

    webapp = web.Application()
    SimpleRequestHandler(dp, bot, secret_token=s.webhook_secret or None).register(
        webapp, path=s.webhook_path
    )
    setup_application(webapp, dp, bot=bot)
    await bot.set_webhook(
        s.webhook_url.rstrip("/") + s.webhook_path, secret_token=s.webhook_secret or None
    )
    runner = web.AppRunner(webapp)
    await runner.setup()
    await web.TCPSite(runner, s.webhook_host, s.webhook_port).start()
    log.info("webhook server started", extra={"port": s.webhook_port})
    stop = asyncio.Event()
    try:
        import signal

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
    except (NotImplementedError, RuntimeError):
        pass
    await stop.wait()
    await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
