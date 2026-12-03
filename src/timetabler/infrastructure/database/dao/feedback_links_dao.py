from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.infrastructure.database.models import FeedbackLink


class FeedbackLinksDAO:
    """Связка «копия фидбек-сообщения → автор», переживает рестарт бота."""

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
        await self.session.execute(
            stmt.on_conflict_do_nothing(index_elements=["copy_message_id"])
        )

    async def get(self, copy_message_id: int) -> tuple[int, int] | None:
        """(user_id, original_message_id) по id копии в чате креатора."""
        query = select(FeedbackLink.user_id, FeedbackLink.original_message_id).where(
            FeedbackLink.copy_message_id == copy_message_id
        )
        row = (await self.session.execute(query)).one_or_none()
        return (row.user_id, row.original_message_id) if row else None
