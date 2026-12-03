import logging
from datetime import datetime
from typing import Any, Awaitable, Callable, TypedDict

from aiogram import BaseMiddleware, Bot
from aiogram.enums.chat_type import ChatType
from aiogram.types import Message, TelegramObject
from dishka import AsyncContainer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.application.services.chat_log import ChatLogService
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
    """Пишет каждое сообщение групповых чатов в chat_messages для админского экспорта.

    Отдельная короткая транзакция на собственном коннекте пула — та же схема,
    что и в CheckBanMiddleware: request-scope сессию не трогаем, чтобы инсерт
    не жил в транзакции обработки апдейта и не держал локи.
    """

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
                logging.getLogger(__name__).exception("Chat message log failed")
            except Exception:
                logging.getLogger(__name__).exception("Chat message log crashed")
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
                    **self._fields(message)
                )

    @staticmethod
    def _fields(message: Message) -> _MessageFields:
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
