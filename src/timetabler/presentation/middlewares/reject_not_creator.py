from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from timetabler.application.config import CreatorConfig


class RejectNotCreatorMiddleware(BaseMiddleware):
    def __init__(self, config: CreatorConfig) -> None:
        self._config = config

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            if not event.text or event.text.strip() != "/admin":
                return await handler(event, data)
        elif not isinstance(event, CallbackQuery):
            return await handler(event, data)

        user = event.from_user
        if user is None:
            return await handler(event, data)

        if user.id == self._config.creator_id:
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            await event.answer("❌ Нет доступа", show_alert=True)
        elif isinstance(event, Message):
            await event.answer("❌ Нет доступа")
        return None
