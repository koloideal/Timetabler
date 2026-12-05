import logging
from datetime import UTC, datetime
from time import monotonic
from zoneinfo import ZoneInfo

from timetabler.application.config import RevisionsConfig
from timetabler.application.exceptions import NotificationError
from timetabler.application.models import DeliveryKind, PublishReport
from timetabler.application.ports import CreatorNotifier
from timetabler.application.ports.repositories import (
    ChannelRepository,
    DeliveryRepository,
    GroupChatLookupRepository,
    UserDeliveryAudienceRepository,
)
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.publishing.planning import select_broadcast_audience
from timetabler.application.scheduling.publishing.revision_delivery import RevisionDeliveryExecutor
from timetabler.application.scheduling.publishing.teacher_changes import TeacherChangeDetector
from timetabler.application.scheduling.publishing.xlsx_distribution import XlsxDistributionService
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import DaySchedule


def changed_revision_groups(revision: Revision, day: DaySchedule) -> set[int]:
    changed = set(revision.changed_groups)
    if not changed and revision.kind == RevisionKind.NEW:
        return set(day.by_group)
    return changed


class PublishRevision:
    def __init__(
        self,
        uow: UnitOfWork,
        channels_dao: ChannelRepository,
        group_chats_dao: GroupChatLookupRepository,
        users_dao: UserDeliveryAudienceRepository,
        deliveries_dao: DeliveryRepository,
        schedule_catalog: ScheduleCatalog,
        teacher_changes: TeacherChangeDetector,
        delivery_executor: RevisionDeliveryExecutor,
        xlsx_distribution: XlsxDistributionService,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
        transitions: RevisionTransitions,
    ) -> None:
        self.uow = uow
        self.channels_dao = channels_dao
        self.group_chats_dao = group_chats_dao
        self.users_dao = users_dao
        self.deliveries_dao = deliveries_dao
        self.schedule_catalog = schedule_catalog
        self.teacher_changes = teacher_changes
        self.delivery_executor = delivery_executor
        self.xlsx_distribution = xlsx_distribution
        self.notifier = notifier
        self.config = config
        self.transitions = transitions
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")

    async def execute(self, revision: Revision, force_all_groups: bool = False) -> None:
        if revision.status == RevisionStatus.PENDING_APPROVAL:
            revision = await self.transitions.confirm(revision)
        started = monotonic()
        day = await self.schedule_catalog.revision_schedule(revision)
        if force_all_groups:
            changed = set(day.by_group)
            changed_teachers = {
                lesson.teacher
                for lessons in day.by_group.values()
                for lesson in lessons
                if lesson.teacher
            }
        else:
            changed = changed_revision_groups(revision, day)
            changed_teachers = await self.teacher_changes.changed_teachers(revision, day)

        audience = select_broadcast_audience(
            await self.channels_dao.get_enabled(),
            await self.group_chats_dao.get_active(),
            await self.users_dao.get_delivery_candidates(),
            changed,
            changed_teachers,
        )
        await self.deliveries_dao.ensure(revision.id, audience.recipients)
        await self.uow.commit()

        planned = audience.planned
        self._events.info(
            "📬 Ревизия #%s на %s: рассылаю — каналов %s, групповых чатов %s, юзеров %s (группы %s)",
            revision.id,
            revision.for_date.strftime("%d.%m.%Y"),
            planned[DeliveryKind.CHANNEL],
            planned[DeliveryKind.CHAT],
            planned[DeliveryKind.DM],
            sorted(changed),
        )

        stats = await self.delivery_executor.execute(
            revision, day, audience, changed, changed_teachers
        )
        revision = await self.transitions.publish(
            revision,
            datetime.now(ZoneInfo(self.config.update_timezone)),
        )
        await self.uow.commit()

        failed = sum(errors for _, errors in stats.values())
        total_age = int((datetime.now(UTC) - revision.detected_at).total_seconds())
        seconds = monotonic() - started
        self._events.info(
            "📤 Ревизия #%s на %s опубликована: каналов %s, чатов %s, юзеров %s%s — рассылка %.1f с, %s с после обнаружения",
            revision.id,
            revision.for_date.strftime("%d.%m.%Y"),
            stats[DeliveryKind.CHANNEL][0],
            stats[DeliveryKind.CHAT][0],
            stats[DeliveryKind.DM][0],
            f", ошибок {failed} (каналов {stats[DeliveryKind.CHANNEL][1]}, чатов {stats[DeliveryKind.CHAT][1]}, юзеров {stats[DeliveryKind.DM][1]})" if failed else "",
            seconds,
            total_age,
        )
        try:
            await self.notifier.notify_revision_report(
                PublishReport(
                    revision=revision,
                    seconds=seconds,
                    age_seconds=total_age,
                    channels=(stats[DeliveryKind.CHANNEL][0], stats[DeliveryKind.CHANNEL][1]),
                    chats=(stats[DeliveryKind.CHAT][0], stats[DeliveryKind.CHAT][1]),
                    users=(stats[DeliveryKind.DM][0], stats[DeliveryKind.DM][1]),
                )
            )
        except NotificationError:
            self._logger.exception("Cannot send revision report to creator")

        try:
            await self.xlsx_distribution.send_for_revision(revision)
        except Exception:
            self._logger.exception("Cannot send schedule xlsx to recipients")
