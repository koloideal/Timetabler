from datetime import datetime
from typing import Any

from sqlalchemy import delete, desc, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.engine.row import Row
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.models import Delivery, DeliveryKind, DeliveryStatus, FailedDelivery
from timetabler.application.ports.repositories import DeliveryRepository
from timetabler.infrastructure.database.models import Delivery as OrmDelivery
from timetabler.infrastructure.database.models import TimetableRevision as OrmRevision


class DeliveriesDAO(DeliveryRepository):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure(self, revision_id: int, recipients: list[tuple[DeliveryKind, int]]) -> None:
        if not recipients:
            return
        stmt = (
            insert(OrmDelivery)
            .values(
                [
                    {"revision_id": revision_id, "kind": kind.value, "chat_id": chat_id}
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
                OrmDelivery.status == DeliveryStatus.PENDING.value,
            )
            .order_by(OrmDelivery.id)
        )
        result = await self.session.execute(query)
        return [self._map_to_domain(d) for d in result.scalars().all()]

    async def set_status(self, delivery_id: int, status: DeliveryStatus, error: str | None = None) -> None:
        stmt = (
            update(OrmDelivery)
            .where(OrmDelivery.id == delivery_id)
            .values(status=status.value, sent_at=func.now(), error=error)
        )
        await self.session.execute(stmt)
        await self.session.flush()

    async def reset_for_revision(self, revision_id: int, kinds: tuple[DeliveryKind, ...]) -> int:
        stmt = (
            update(OrmDelivery)
            .where(
                OrmDelivery.revision_id == revision_id,
                OrmDelivery.kind.in_([kind.value for kind in kinds]),
            )
            .values(status=DeliveryStatus.PENDING.value, error=None)
        )
        result = await self.session.execute(stmt)
        assert isinstance(result, CursorResult)
        await self.session.flush()
        return result.rowcount or 0

    async def delete_before(self, cutoff: datetime) -> int:
        stmt = delete(OrmDelivery).where(
            OrmDelivery.sent_at.isnot(None),
            OrmDelivery.sent_at < cutoff,
        )
        result = await self.session.execute(stmt)
        assert isinstance(result, CursorResult)
        await self.session.flush()
        return result.rowcount or 0

    async def failed_since(self, cutoff: datetime) -> int:
        query = (
            select(func.count())
            .where(
                OrmDelivery.status == DeliveryStatus.FAILED.value,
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
            .where(OrmDelivery.status == DeliveryStatus.FAILED.value)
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
        stmt = delete(OrmDelivery).where(OrmDelivery.id == delivery_id)
        result = await self.session.execute(stmt)
        assert isinstance(result, CursorResult)
        await self.session.flush()
        return bool(result.rowcount)

    def _map_failed(self, row: Row[Any]) -> FailedDelivery:
        return FailedDelivery(
            id=row.id,
            kind=DeliveryKind(row.kind),
            chat_id=row.chat_id,
            error=row.error,
            sent_at=row.sent_at,
            for_date=row.for_date,
        )

    def _map_to_domain(self, orm_delivery: OrmDelivery) -> Delivery:
        return Delivery(
            id=orm_delivery.id,
            revision_id=orm_delivery.revision_id,
            kind=DeliveryKind(orm_delivery.kind),
            chat_id=orm_delivery.chat_id,
            status=DeliveryStatus(orm_delivery.status),
            sent_at=orm_delivery.sent_at,
            error=orm_delivery.error,
        )
