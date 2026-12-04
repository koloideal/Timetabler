from datetime import datetime

from timetabler.application.models import ChatMessage
from timetabler.infrastructure.database.dao import ChatMessagesDAO


class ChatLogService:
    PAGE_SIZE = 200

    def __init__(self, chat_messages_dao: ChatMessagesDAO) -> None:
        self.chat_messages_dao = chat_messages_dao

    async def record(
        self,
        *,
        chat_id: int,
        message_id: int,
        sent_at: datetime,
        from_user_id: int | None,
        from_name: str | None,
        from_username: str | None,
        kind: str,
        text: str | None,
        file_id: str | None,
        file_name: str | None,
        file_size: int | None,
    ) -> bool:
        return await self.chat_messages_dao.add(
            chat_id=chat_id,
            message_id=message_id,
            sent_at=sent_at,
            from_user_id=from_user_id,
            from_name=from_name,
            from_username=from_username,
            kind=kind,
            text=text,
            file_id=file_id,
            file_name=file_name,
            file_size=file_size,
        )

    async def page(
        self, chat_id: int, page: int, page_size: int | None = None
    ) -> tuple[list[ChatMessage], int]:
        """page=0 — самые свежие сообщения, page=1 — предыдущая порция и т.д."""
        size = page_size or self.PAGE_SIZE
        total = await self.chat_messages_dao.count(chat_id)
        end = max(0, total - page * size)
        start = max(0, end - size)
        messages = await self.chat_messages_dao.get_page(chat_id, start, end - start)
        return messages, total
