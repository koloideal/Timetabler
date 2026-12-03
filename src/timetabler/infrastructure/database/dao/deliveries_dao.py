from datetime import date, datetime
from typing import cast

from sqlalchemy import delete, desc, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.engine.row import Row
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.domain.schemas import Delivery, FailedDelivery
from timetabler.infrastructure.database.models import Delivery as OrmDelivery
from timetabler.infrastructure.database.models import TimetableRevision as OrmRevision


class DeliveriesDAO:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure(self, revision_id: int, recipients: list[tuple[str, int]]) -> None:
        if not recipients:
            return
        stmt = (
            insert(OrmDelivery)
            .values(
                [
                    {"revision_id": revision_id, "kind": kind, "chat_id": chat_id}
                    for kind, chat_id in recipients
                ]
            )
            .on_conflict_do_nothing(
                index_elements=["revision_id", "kind", "chat_id"]
            )
        )
        await self.session.execute(stmt)
        await self.session.flush()

    async def get_pending(self, revision_id: int) -> list[Delivery]:
        query = (
            select(OrmDelivery)
            .where(
                OrmDelivery.revision_id == revision_id,
                OrmDelivery.status == "pending",
            )
            .order_by(OrmDelivery.id)
        )
        result = await self.session.execute(query)
        return [self._map_to_domain(d) for d in result.scalars().all()]

    async def set_status(self, delivery_id: int, status: str, error: str | None = None) -> None:
        stmt = (
            update(OrmDelivery)
            .where(OrmDelivery.id == delivery_id)
            .values(status=status, sent_at=func.now(), error=error)
        )
        await self.session.execute(stmt)
        await self.session.flush()

    async def reset_for_revision(self, revision_id: int, kinds: tuple[str, ...]) -> int:
        stmt = (
            update(OrmDelivery)
            .where(
                OrmDelivery.revision_id == revision_id,
                OrmDelivery.kind.in_(kinds),
            )
            .values(status="pending", error=None)
        )
        result = cast(CursorResult[object], await self.session.execute(stmt))
        await self.session.flush()
        return result.rowcount or 0

    async def delete_before(self, cutoff: datetime) -> int:
        stmt = delete(OrmDelivery).where(
            OrmDelivery.sent_at.isnot(None),
            OrmDelivery.sent_at < cutoff,
        )
        result = cast(CursorResult[object], await self.session.execute(stmt))
        await self.session.flush()
        return result.rowcount or 0

    async def failed_since(self, cutoff: datetime) -> int:
        query = (
            select(func.count())
            .where(
                OrmDelivery.status == "failed",
                OrmDelivery.sent_at >= cutoff,
            )
        )
        result = await self.session.execute(query)
        return result.scalar_one()

    _FAILED_COLS = (
        OrmDelivery.id,
        OrmDelivery.kind,
        OrmDelivery.chat_id,
        OrmDelivery.error,
        OrmDelivery.sent_at,
        OrmRevision.for_date,
    )

    async def recent_failed(self, limit: int = 50) -> list[FailedDelivery]:
        query = (
            select(*self._FAILED_COLS)
            .join(OrmRevision, OrmDelivery.revision_id == OrmRevision.id)
            .where(OrmDelivery.status == "failed")
            .order_by(desc(OrmDelivery.id))
            .limit(limit)
        )
        rows = (await self.session.execute(query)).all()
        return [self._map_failed(r) for r in rows]

    async def get_failed(self, delivery_id: int) -> FailedDelivery | None:
        query = (
            select(*self._FAILED_COLS)
            .join(OrmRevision, OrmDelivery.revision_id == OrmRevision.id)
            .where(OrmDelivery.id == delivery_id)
        )
        row = (await self.session.execute(query)).one_or_none()
        return self._map_failed(row) if row else None

    async def delete(self, delivery_id: int) -> bool:
        result = cast(
            CursorResult[object],
            await self.session.execute(
                delete(OrmDelivery).where(OrmDelivery.id == delivery_id)
            ),
        )
        await self.session.flush()
        return bool(result.rowcount)

    @staticmethod
    def _map_failed(
        row: Row[int, str, int, str | None, datetime | None, date]
    ) -> FailedDelivery:
        return FailedDelivery(
            id=row.id,
            kind=row.kind,
            chat_id=row.chat_id,
            error=row.error,
            sent_at=row.sent_at,
            for_date=row.for_date,
        )

    @staticmethod
    def _map_to_domain(orm_delivery: OrmDelivery) -> Delivery:
        return Delivery(
            id=orm_delivery.id,
            revision_id=orm_delivery.revision_id,
            kind=orm_delivery.kind,
            chat_id=orm_delivery.chat_id,
            status=orm_delivery.status,
            sent_at=orm_delivery.sent_at,
            error=orm_delivery.error,
        )
