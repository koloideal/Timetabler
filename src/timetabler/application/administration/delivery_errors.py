from timetabler.application.models import (
    DeliveryErrorDashboard,
    DeliveryErrorFilter,
    DeliveryErrorView,
    DeliveryKind,
    FailedDelivery,
)
from timetabler.application.ports.repositories import DeliveryRepository, UserLookupRepository


def is_blocked_error(error: str | None) -> bool:
    return bool(error) and "forbidden" in (error or "").lower()


class DeliveryErrorsService:
    def __init__(self, deliveries: DeliveryRepository, users: UserLookupRepository) -> None:
        self.deliveries = deliveries
        self.users = users

    async def dashboard(
        self,
        limit: int = 50,
        filter: DeliveryErrorFilter = DeliveryErrorFilter.ALL,
    ) -> DeliveryErrorDashboard:
        rows = await self.deliveries.recent_failed(limit)
        blocked = [row for row in rows if is_blocked_error(row.error)]
        other = [row for row in rows if not is_blocked_error(row.error)]
        if filter == DeliveryErrorFilter.BLOCKED:
            selected = blocked
        elif filter == DeliveryErrorFilter.OTHER:
            selected = other
        else:
            selected = rows
        return DeliveryErrorDashboard(
            rows=[await self._view(row) for row in selected],
            filter=filter,
            total_count=len(rows),
            blocked_count=len(blocked),
            other_count=len(other),
        )

    async def get_failed(self, delivery_id: int) -> DeliveryErrorView | None:
        row = await self.deliveries.get_failed(delivery_id)
        return await self._view(row) if row is not None else None

    async def delete(self, delivery_id: int) -> bool:
        return await self.deliveries.delete(delivery_id)

    async def _view(self, row: FailedDelivery) -> DeliveryErrorView:
        user = await self.users.get_by_id(row.chat_id) if row.kind == DeliveryKind.DM else None
        return DeliveryErrorView(
            id=row.id,
            kind=row.kind,
            chat_id=row.chat_id,
            error=row.error,
            sent_at=row.sent_at,
            for_date=row.for_date,
            blocked=is_blocked_error(row.error),
            username=user.username if user is not None else None,
            user_exists=user is not None,
        )
