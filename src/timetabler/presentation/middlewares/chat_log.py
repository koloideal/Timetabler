import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, TypedDict

from aiogram import BaseMiddleware, Bot
from aiogram.enums.chat_type import ChatType
from aiogram.types import Message, TelegramObject
from dishka import AsyncContainer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.infrastructure.database.dao import ChatMessagesDAO, GroupChatsDAO


class _MessageFields(TypedDict):
    chat_id: int
    message_id: int
    sent_at: datetime
    from_user_id: int | None
    from_name: str | None
    from_username: str | None
    kind: str
    text: str | None
    file_id: str | None
    file_name: str | None
    file_size: int | None


class ChatLogMiddleware(BaseMiddleware):
    def __init__(self) -> None:
        self._logger = logging.getLogger(__name__)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            try:
                await self._log(event, data)
            except (SQLAlchemyError, OSError):
                self._logger.exception("Chat message log failed")
            except Exception:
                self._logger.exception("Chat message log crashed")
        return await handler(event, data)

    async def _log(self, message: Message, data: dict[str, Any]) -> None:
        if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            return
        bot: Bot | None = data.get("bot") or message.bot
        if bot is not None and message.from_user and message.from_user.id == bot.id:
            return

        container: AsyncContainer = data["dishka_container"]
        session_maker = await container.get(async_sessionmaker[AsyncSession])
        async with session_maker() as session:
            async with session.begin():
                if await GroupChatsDAO(session).get_by_id(message.chat.id) is None:
                    return
                await ChatLogService(ChatMessagesDAO(session)).record(
                    **message_fields(message)
                )


def message_fields(message: Message) -> _MessageFields:
    kind = str(getattr(message.content_type, "value", message.content_type))
    text = message.html_text or None
    file_id = file_name = file_size = None

    media = getattr(message, kind, None)
    if kind == "photo" and message.photo:
        media = message.photo[-2] if len(message.photo) > 1 else message.photo[-1]
    if media is not None and hasattr(media, "file_id"):
        file_id = media.file_id
        file_size = getattr(media, "file_size", None)
        file_name = getattr(media, "file_name", None)

    from_user = message.from_user
    sender_chat = message.sender_chat
    return {
        "chat_id": message.chat.id,
        "message_id": message.message_id,
        "sent_at": message.date,
        "from_user_id": from_user.id if from_user else None,
        "from_name": (
            (from_user.full_name if from_user else None)
            or (sender_chat.title if sender_chat else None)
        ),
        "from_username": (
            (from_user.username if from_user else None)
            or (sender_chat.username if sender_chat else None)
        ),
        "kind": kind,
        "text": text,
        "file_id": file_id,
        "file_name": file_name,
        "file_size": file_size,
    }
