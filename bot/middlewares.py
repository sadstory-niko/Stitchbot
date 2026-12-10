"""Middlewares: user language/settings injection and Telegram 429 retries."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.client.session.middlewares.base import BaseRequestMiddleware, NextRequestMiddlewareType
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import TelegramMethod
from aiogram.methods.base import Response, TelegramType
from aiogram.types import TelegramObject, User

from locales import pick_lang

log = logging.getLogger(__name__)


class LangMiddleware(BaseMiddleware):
    """Adds ``lang`` and ``user_settings`` to handler data."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        app = data["app"]
        if user is not None:
            us = await app.repo.get(user.id)
            data["user_settings"] = us
            data["lang"] = us.lang or pick_lang(user.language_code)
        else:
            data["lang"] = pick_lang(None)
        return await handler(event, data)


class RetryAfterMiddleware(BaseRequestMiddleware):
    """Repeat a Bot API call after ``retry_after`` seconds when Telegram answers 429."""

    def __init__(self, attempts: int = 3) -> None:
        self.attempts = attempts

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: TelegramMethod[TelegramType],
    ) -> Response[TelegramType]:
        for _ in range(self.attempts):
            try:
                return await make_request(bot, method)
            except TelegramRetryAfter as e:
                log.warning("telegram 429", extra={"retry_after": e.retry_after})
                await asyncio.sleep(e.retry_after + 0.5)
        return await make_request(bot, method)
