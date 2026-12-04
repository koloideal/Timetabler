import logging
from datetime import datetime, timezone
from time import monotonic
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramAPIError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.models import DeliveryKind, PublishReport
from timetabler.application.ports import CreatorNotifier
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.publishing.planning import select_broadcast_audience
from timetabler.application.scheduling.publishing.revision_delivery import RevisionDeliveryExecutor
from timetabler.application.scheduling.publishing.teacher_changes import TeacherChangeDetector
from timetabler.application.scheduling.publishing.xlsx_distribution import XlsxDistributionService
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import DaySchedule
from timetabler.infrastructure.config.app import RevisionsConfig
from timetabler.infrastructure.database.dao import (
    ChannelsDAO,
    DeliveriesDAO,
    GroupChatsDAO,
    RevisionsDAO,
    UsersDAO,
)


def changed_revision_groups(revision: Revision, day: DaySchedule) -> set[int]:
    changed = set(revision.changed_groups)
    if not changed and revision.kind == RevisionKind.NEW:
        return set(day.by_group)
    return changed


class PublishRevision:
    def __init__(
        self,
        session: AsyncSession,
        revisions_dao: RevisionsDAO,
        channels_dao: ChannelsDAO,
        group_chats_dao: GroupChatsDAO,
        users_dao: UsersDAO,
        deliveries_dao: DeliveriesDAO,
        schedule_catalog: ScheduleCatalog,
        teacher_changes: TeacherChangeDetector,
        delivery_executor: RevisionDeliveryExecutor,
        xlsx_distribution: XlsxDistributionService,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
    ) -> None:
        self.session = session
        self.revisions_dao = revisions_dao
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
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")

    async def execute(self, revision: Revision, force_all_groups: bool = False) -> None:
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
            await self.users_dao.get_all(),
            changed,
            changed_teachers,
        )
        await self.deliveries_dao.ensure(revision.id, audience.recipients)
        await self.session.commit()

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
        await self.revisions_dao.update_fields(
            revision.id,
            status=RevisionStatus.PUBLISHED,
            published_at=datetime.now(ZoneInfo(self.config.update_timezone)),
        )
        await self.session.commit()

        failed = sum(errors for _, errors in stats.values())
        total_age = int((datetime.now(timezone.utc) - revision.detected_at).total_seconds())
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
        except TelegramAPIError:
            self._logger.exception("Cannot send revision report to creator")

        try:
            await self.xlsx_distribution.send_for_revision(revision)
        except (TelegramAPIError, SQLAlchemyError, OSError):
            self._logger.exception("Cannot send schedule xlsx to recipients")
