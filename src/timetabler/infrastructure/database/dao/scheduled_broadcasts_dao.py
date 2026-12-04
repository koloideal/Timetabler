from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.models import ScheduledBroadcast
from timetabler.application.ports.repositories import ScheduledBroadcastRepository
from timetabler.infrastructure.database.dao.base import SqlAlchemyDAO
from timetabler.infrastructure.database.models import ScheduledBroadcast as OrmScheduledBroadcast


class ScheduledBroadcastsDAO(SqlAlchemyDAO, ScheduledBroadcastRepository):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        label: str,
        src_chat_id: int,
        src_message_ids: list[int],
        run_at: datetime,
        user_ids: list[int],
        chat_ids: list[int],
    ) -> int:
        row = OrmScheduledBroadcast(
            label=label,
            src_chat_id=src_chat_id,
            src_message_ids=src_message_ids,
            run_at=run_at,
            user_ids=user_ids,
            chat_ids=chat_ids,
        )
        self.session.add(row)
        await self.flush()
        return int(row.id)

    async def list_all(self) -> list[ScheduledBroadcast]:
        result = await self.execute(
            select(OrmScheduledBroadcast).order_by(OrmScheduledBroadcast.run_at)
        )
        return [
            ScheduledBroadcast(
                id=int(r.id),
                label=r.label,
                src_chat_id=r.src_chat_id,
                src_message_ids=list(r.src_message_ids),
                run_at=r.run_at,
                user_ids=list(r.user_ids),
                chat_ids=list(r.chat_ids),
            )
            for r in result.scalars().all()
        ]

    async def delete(self, row_id: int) -> None:
        await self.execute(
            delete(OrmScheduledBroadcast).where(OrmScheduledBroadcast.id == row_id)
        )
