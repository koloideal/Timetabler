from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.models import ChatMessage
from timetabler.application.ports.repositories import ChatMessageRepository
from timetabler.infrastructure.database.dao.base import SqlAlchemyDAO
from timetabler.infrastructure.database.models import ChatMessage as OrmChatMessage


class ChatMessagesDAO(SqlAlchemyDAO, ChatMessageRepository):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self,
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
        stmt = (
            insert(OrmChatMessage)
            .values(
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
            .on_conflict_do_nothing(constraint="uq_chat_messages_chat_msg")
        )
        result = await self.execute(stmt)
        assert isinstance(result, CursorResult)
        return result.rowcount > 0

    async def get_page(
        self, chat_id: int, offset: int, limit: int
    ) -> list[ChatMessage]:
        query = (
            select(OrmChatMessage)
            .where(OrmChatMessage.chat_id == chat_id)
            .order_by(OrmChatMessage.sent_at, OrmChatMessage.message_id)
            .offset(offset)
            .limit(limit)
        )
        result = await self.execute(query)
        return [self._map_to_domain(m) for m in result.scalars().all()]

    async def count(self, chat_id: int) -> int:
        query = (
            select(func.count())
            .select_from(OrmChatMessage)
            .where(OrmChatMessage.chat_id == chat_id)
        )
        return int((await self.execute(query)).scalar_one())

    async def delete_before(self, cutoff: datetime) -> int:
        result = await self.execute(
            delete(OrmChatMessage).where(OrmChatMessage.sent_at < cutoff)
        )
        assert isinstance(result, CursorResult)
        await self.flush()
        return result.rowcount or 0

    def _map_to_domain(self, orm: OrmChatMessage) -> ChatMessage:
        return ChatMessage(
            id=orm.id,
            chat_id=orm.chat_id,
            message_id=orm.message_id,
            sent_at=orm.sent_at,
            from_user_id=orm.from_user_id,
            from_name=orm.from_name,
            from_username=orm.from_username,
            kind=orm.kind,
            text=orm.text,
            file_id=orm.file_id,
            file_name=orm.file_name,
            file_size=orm.file_size,
        )
