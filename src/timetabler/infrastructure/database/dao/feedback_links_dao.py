from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.ports.repositories import FeedbackLinkRepository
from timetabler.infrastructure.database.dao.base import SqlAlchemyDAO
from timetabler.infrastructure.database.models import FeedbackLink


class FeedbackLinksDAO(SqlAlchemyDAO, FeedbackLinkRepository):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self, copy_message_id: int, user_id: int, original_message_id: int
    ) -> None:
        stmt = pg_insert(FeedbackLink).values(
            copy_message_id=copy_message_id,
            user_id=user_id,
            original_message_id=original_message_id,
        )
        await self.execute(
            stmt.on_conflict_do_nothing(index_elements=["copy_message_id"])
        )

    async def get(self, copy_message_id: int) -> tuple[int, int] | None:
        query = select(FeedbackLink.user_id, FeedbackLink.original_message_id).where(
            FeedbackLink.copy_message_id == copy_message_id
        )
        row = (await self.execute(query)).one_or_none()
        return (row.user_id, row.original_message_id) if row else None

    async def delete_before(self, cutoff: datetime) -> int:
        result = await self.execute(
            delete(FeedbackLink).where(FeedbackLink.created_at < cutoff)
        )
        assert isinstance(result, CursorResult)
        await self.flush()
        return result.rowcount or 0
