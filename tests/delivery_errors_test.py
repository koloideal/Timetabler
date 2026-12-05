import asyncio
from datetime import UTC, date, datetime

from timetabler.application.administration.delivery_errors import DeliveryErrorsService
from timetabler.application.models import DeliveryErrorFilter, DeliveryKind, FailedDelivery
from timetabler.domain.users import User


class FakeDeliveries:
    def __init__(self) -> None:
        self.rows = [
            FailedDelivery(1, DeliveryKind.DM, 10, "forbidden: bot blocked", datetime.now(UTC), date(2026, 1, 1)),
            FailedDelivery(2, DeliveryKind.CHAT, 20, "database timeout", datetime.now(UTC), date(2026, 1, 1)),
        ]

    async def recent_failed(self, limit: int):
        return self.rows[:limit]

    async def get_failed(self, delivery_id):
        return next((row for row in self.rows if row.id == delivery_id), None)

    async def delete(self, delivery_id):
        return True


class FakeUsers:
    async def get_by_id(self, user_id):
        if user_id == 10:
            return User(
                user_id=10,
                username="student",
                is_banned=False,
                notifications_enabled=True,
                groups=[],
                created_at=datetime.now(UTC),
            )
        return None


def test_dashboard_filters_and_enriches_errors() -> None:
    async def run() -> None:
        service = DeliveryErrorsService(FakeDeliveries(), FakeUsers())
        dashboard = await service.dashboard(filter=DeliveryErrorFilter.BLOCKED)
        assert dashboard.total_count == 2
        assert dashboard.blocked_count == 1
        assert dashboard.other_count == 1
        assert len(dashboard.rows) == 1
        assert dashboard.rows[0].blocked is True
        assert dashboard.rows[0].username == "student"
        assert dashboard.rows[0].user_exists is True

    asyncio.run(run())


def test_detail_is_enriched_read_model() -> None:
    async def run() -> None:
        service = DeliveryErrorsService(FakeDeliveries(), FakeUsers())
        row = await service.get_failed(1)
        assert row is not None
        assert row.username == "student"
        assert row.blocked is True
        missing = await service.get_failed(99)
        assert missing is None

    asyncio.run(run())
