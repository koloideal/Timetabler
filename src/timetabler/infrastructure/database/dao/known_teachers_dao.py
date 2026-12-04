from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.ports.repositories import KnownTeacherRepository
from timetabler.infrastructure.database.dao.base import SqlAlchemyDAO
from timetabler.infrastructure.database.models import KnownTeacher


class KnownTeachersDAO(SqlAlchemyDAO, KnownTeacherRepository):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_names(self) -> list[str]:
        query = select(KnownTeacher.name).order_by(func.lower(KnownTeacher.name))
        result = await self.execute(query)
        return list(result.scalars().all())

    async def touch(self, names: Iterable[str]) -> None:
        clean = {n.strip() for n in names if n and n.strip()}
        if not clean:
            return
        stmt = pg_insert(KnownTeacher).values([{"name": n} for n in clean])
        stmt = stmt.on_conflict_do_update(
            index_elements=["name"],
            set_={"last_seen_at": func.now()},
        )
        await self.execute(stmt)
