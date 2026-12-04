from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from time import monotonic
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update
from dishka import AsyncContainer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.infrastructure.database.dao import UsersDAO


class CheckBanMiddleware(BaseMiddleware):
    _TTL_SECONDS = 60

    def __init__(self) -> None:
        self._cache: dict[int, tuple[bool, float]] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        update = event

        if not update or not isinstance(update, Update):
            return await handler(event, data)

        user_id = None

        if update.message and update.message.from_user:
            user_id = update.message.from_user.id
        elif update.callback_query and update.callback_query.from_user:
            user_id = update.callback_query.from_user.id

        if not user_id:
            return await handler(event, data)

        cached = self._cache.get(user_id)
        if cached is not None and cached[1] > monotonic():
            banned = cached[0]
        else:
            container: AsyncContainer = data["dishka_container"]
            session_maker = await container.get(async_sessionmaker[AsyncSession])
            async with session_maker() as session:
                async with session.begin():
                    dao = UsersDAO(session)
                    user = await dao.get_by_id(user_id)
                    banned = user.is_banned if user else False
                    state = await dao.get_state(user_id)
                    if state is not None and state.bot_blocked:
                        await dao.set_bot_blocked(user_id, False)
                    await dao.touch_last_seen(user_id, datetime.now(UTC))
            self._cache[user_id] = (banned, monotonic() + self._TTL_SECONDS)

        if banned:
            message_text = "🔒 Вы заблокированы"

            if update.message:
                await update.message.answer(message_text)
            elif update.callback_query:
                await update.callback_query.answer(message_text, show_alert=True)

            return None

        return await handler(event, data)
