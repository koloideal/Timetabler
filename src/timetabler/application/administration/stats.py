from datetime import datetime, timedelta

from timetabler.application.config import PollerConfig
from timetabler.application.models import DashboardStats
from timetabler.application.ports.repositories import (
    DeliveryRepository,
    RevisionReadRepository,
    SettingsRepository,
    UserActivityRepository,
)


class StatsService:
    def __init__(
        self,
        users_dao: UserActivityRepository,
        deliveries_dao: DeliveryRepository,
        revisions_dao: RevisionReadRepository,
        settings_dao: SettingsRepository,
        poller_config: PollerConfig,
    ) -> None:
        self.users_dao = users_dao
        self.deliveries_dao = deliveries_dao
        self.revisions_dao = revisions_dao
        self.settings_dao = settings_dao
        self.poller_config = poller_config

    async def dashboard(self, now: datetime) -> DashboardStats:
        week = now - timedelta(days=7)
        month = now - timedelta(days=30)
        users = await self.users_dao.stats(now)
        errors = await self.deliveries_dao.failed_since(week)
        latency = await self.revisions_dao.median_latency_since(month)
        raw_heartbeat = await self.settings_dao.get(self.poller_config.heartbeat_key)
        age: float | None = None
        if raw_heartbeat:
            try:
                age = (now - datetime.fromisoformat(raw_heartbeat)).total_seconds()
            except ValueError:
                age = None
        return DashboardStats(
            users=users,
            delivery_errors_7d=errors,
            median_latency_seconds=latency,
            poller_age_seconds=age,
        )
