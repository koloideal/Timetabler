import asyncio
import logging
from datetime import UTC, datetime

from timetabler.application.config import CreatorConfig, RevisionsConfig
from timetabler.application.models import RevisionAnomalyReport
from timetabler.application.ports import ScheduleAdminNotifier
from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    RevisionWriteRepository,
    UserDeliveryAudienceRepository,
    UserDeliveryStateRepository,
)
from timetabler.domain.revisions import Revision
from timetabler.domain.schedule_anomalies import detect_schedule_anomalies


class RevisionAnomalyReportService:
    def __init__(
        self,
        revision_reads: RevisionReadRepository,
        revision_writes: RevisionWriteRepository,
        admin_audience: UserDeliveryAudienceRepository,
        delivery_states: UserDeliveryStateRepository,
        notifier: ScheduleAdminNotifier,
        creator_config: CreatorConfig,
        config: RevisionsConfig,
    ) -> None:
        self.revision_reads = revision_reads
        self.revision_writes = revision_writes
        self.admin_audience = admin_audience
        self.delivery_states = delivery_states
        self.notifier = notifier
        self.creator_id = creator_config.creator_id
        self.config = config
        self._events = logging.getLogger("events")
        self._logger = logging.getLogger(__name__)

    async def inspect(
        self, revision: Revision, review_seconds: int
    ) -> RevisionAnomalyReport:
        entries = await self.revision_reads.get_entries(revision.id)
        anomalies = detect_schedule_anomalies(entries, revision.base_audiences)
        return RevisionAnomalyReport(
            revision=revision,
            anomalies=tuple(anomalies),
            review_seconds=review_seconds,
            detected_at=datetime.now(UTC),
        )

    async def ensure_reported(self, report: RevisionAnomalyReport) -> bool:
        current = await self.revision_reads.get_by_id(report.revision.id)
        if current is not None and current.anomaly_reported_at is not None:
            return True
        if current is None and report.revision.anomaly_reported_at is not None:
            return True
        recipient_ids = await self._recipient_ids()
        if not recipient_ids:
            self._logger.warning(
                "No schedule-admin recipients for anomaly report of revision #%s",
                report.revision.id,
            )
            return False
        delivered = 0
        forbidden = 0
        transient_failures = 0
        for index, user_id in enumerate(recipient_ids):
            if index:
                await asyncio.sleep(self.config.send_delay_seconds)
            delivery = await self.notifier.notify_anomaly_report(user_id, report)
            if delivery.forbidden:
                forbidden += 1
                await self.delivery_states.set_bot_blocked(user_id, True)
            elif delivery.failed:
                transient_failures += 1
            else:
                delivered += 1
        if delivered or (forbidden and not transient_failures):
            marked = await self.revision_writes.mark_anomaly_reported(
                report.revision.id, datetime.now(UTC)
            )
            if marked is not None:
                self._events.info(
                    "🚨 Аномалии ревизии #%s: отправлено %s/%s админам",
                    report.revision.id,
                    delivered,
                    len(recipient_ids),
                )
                return True
        return False

    async def _recipient_ids(self) -> list[int]:
        recipients = await self.admin_audience.get_schedule_admins(self.creator_id)
        recipient_ids = [user.user_id for user in recipients]
        if self.creator_id not in recipient_ids:
            state = await self.delivery_states.get_state(self.creator_id)
            if state is None or not state.bot_blocked:
                recipient_ids.insert(0, self.creator_id)
        return recipient_ids
