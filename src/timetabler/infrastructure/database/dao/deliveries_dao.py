from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.domain.schemas import Delivery
from timetabler.infrastructure.database.models import Delivery as OrmDelivery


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
        result = await self.session.execute(stmt)
        await self.session.flush()
        return result.rowcount or 0

    async def delete_before(self, cutoff: datetime) -> int:
        stmt = delete(OrmDelivery).where(
            OrmDelivery.sent_at.isnot(None),
            OrmDelivery.sent_at < cutoff,
        )
        result = await self.session.execute(stmt)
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
