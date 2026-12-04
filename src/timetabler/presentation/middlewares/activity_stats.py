import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from dishka import AsyncContainer

from timetabler.application.exceptions import StorageError
from timetabler.application.recipients.track_user_activity import TrackUserActivity


class ActivityStatsMiddleware(BaseMiddleware):
    def __init__(self) -> None:
        self._logger = logging.getLogger(__name__)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        result = await handler(event, data)
        try:
            await self._count(event, data)
        except (StorageError, OSError):
            self._logger.exception("Activity stats write failed")
        return result

    async def _count(self, event: TelegramObject, data: dict[str, Any]) -> None:
        button_clicks = start_count = 0
        user_id: int | None = None
        if isinstance(event, CallbackQuery):
            button_clicks = 1
            user_id = event.from_user.id
        elif (
            isinstance(event, Message)
            and event.text
            and event.text.startswith("/start")
            and event.from_user
        ):
            start_count = 1
            user_id = event.from_user.id
        if user_id is None:
            return

        container: AsyncContainer = data["dishka_container"]
        async with container() as scope:
            use_case = await scope.get(TrackUserActivity)
            await use_case.execute(
                user_id,
                button_clicks=button_clicks,
                start_count=start_count,
            )
