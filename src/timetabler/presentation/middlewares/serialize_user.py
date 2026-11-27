import asyncio
from typing import Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update


class SerializeUserMiddleware(BaseMiddleware):
    """Сериализует обработку апдейтов одного юзера через asyncio-lock.

    Без этого одновременные апдейты одного юзера (быстрые клики, бэклог
    после рестарта) конкурентно пишут в одну строку users: один держит
    row-lock, остальные встают за ним — и каждый заблокированный апдейт
    держит коннект пула БД. Сериализация переносит очередь с уровня БД
    (очередь держит коннекты) на уровень приложения (очередь не держит
    ничего): апдейт ждёт лок ДО открытия транзакции.
    """

    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, object]], Awaitable[object]],
        event: TelegramObject,
        data: dict[str, object],
    ) -> object | None:
        if not isinstance(event, Update):
            return await handler(event, data)

        user_id = None
        if event.message and event.message.from_user:
            user_id = event.message.from_user.id
        elif event.callback_query and event.callback_query.from_user:
            user_id = event.callback_query.from_user.id

        if user_id is None:
            return await handler(event, data)

        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            return await handler(event, data)
