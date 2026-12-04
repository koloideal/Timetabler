import asyncio
import logging
from datetime import date, datetime, timezone
from time import monotonic
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramAPIError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.application.models import DeliveryKind, GroupChatDeliveryResult, PublishReport
from timetabler.application.ports import CreatorNotifier, ScheduleSender
from timetabler.application.services.broadcast_planning import select_broadcast_audience
from timetabler.application.services.channel_delivery import ChannelDeliveryService
from timetabler.application.services.direct_message_delivery import DirectMessageDeliveryService
from timetabler.application.services.group_chat_delivery import GroupChatDeliveryService
from timetabler.application.services.revision_delivery import RevisionDeliveryExecutor
from timetabler.application.services.schedule_catalog import ScheduleCatalog
from timetabler.application.services.sheets import SheetsService
from timetabler.application.services.teacher_changes import TeacherChangeDetector
from timetabler.application.services.xlsx_distribution import XlsxDistributionService
from timetabler.domain.recipients import GroupChat
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import DaySchedule
from timetabler.domain.timing import LessonTimingResolver
from timetabler.infrastructure.config.app import RevisionsConfig
from timetabler.infrastructure.database.dao import (
    ChannelsDAO,
    DeliveriesDAO,
    GroupChatsDAO,
    KnownTeachersDAO,
    RevisionsDAO,
    SentMessagesDAO,
    SheetSourcesDAO,
    StudyGroupsDAO,
    UsersDAO,
)
from timetabler.infrastructure.sheets import GoogleSheetsClient


def _changed_groups(revision: Revision, day: DaySchedule) -> set[int]:
    changed = set(revision.changed_groups)
    if not changed and revision.kind == RevisionKind.NEW:
        return set(day.by_group)
    return changed


class BroadcastService:
    def __init__(
        self,
        sender: ScheduleSender,
        session: AsyncSession,
        session_maker: async_sessionmaker[AsyncSession],
        users_dao: UsersDAO,
        group_chats_dao: GroupChatsDAO,
        channels_dao: ChannelsDAO,
        study_groups_dao: StudyGroupsDAO,
        revisions_dao: RevisionsDAO,
        sent_messages_dao: SentMessagesDAO,
        deliveries_dao: DeliveriesDAO,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
        timing: LessonTimingResolver,
        creator_id: int,
        sheets_client: GoogleSheetsClient | None = None,
        sheets_service: SheetsService | None = None,
    ) -> None:
        self.sender = sender
        self.session = session
        self.session_maker = session_maker
        self.users_dao = users_dao
        self.group_chats_dao = group_chats_dao
        self.channels_dao = channels_dao
        self.study_groups_dao = study_groups_dao
        self.revisions_dao = revisions_dao
        self.sent_messages_dao = sent_messages_dao
        self.deliveries_dao = deliveries_dao
        self.notifier = notifier
        self.config = config
        self.timing = timing
        self.creator_id = creator_id
        self.sheets_client = sheets_client
        self.sheets_service = sheets_service
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")
        self.schedule_catalog = ScheduleCatalog(
            revisions_dao,
            study_groups_dao,
            timing,
            ZoneInfo(config.update_timezone),
            creator_id,
        )
        self.group_chat_delivery = GroupChatDeliveryService(
            sender, group_chats_dao, sent_messages_dao, config
        )
        self.channel_delivery = ChannelDeliveryService(
            sender, channels_dao, sent_messages_dao, notifier, config
        )
        self.direct_delivery = DirectMessageDeliveryService(
            sender, users_dao, sent_messages_dao
        )
        self.teacher_changes = TeacherChangeDetector(
            revisions_dao, self.schedule_catalog
        )
        self.delivery_executor = RevisionDeliveryExecutor(
            session,
            deliveries_dao,
            group_chats_dao,
            self.channel_delivery,
            self.group_chat_delivery,
            self.direct_delivery,
            config,
        )
        self.xlsx_distribution = XlsxDistributionService(
            sender,
            session,
            users_dao,
            revisions_dao,
            notifier,
            config,
            sheets_service,
        )

    async def day_schedule(
        self, for_date: date, viewer_id: int | None = None
    ) -> DaySchedule:
        return await self.schedule_catalog.day_schedule(for_date, viewer_id)

    async def revision_schedule(self, revision: Revision) -> DaySchedule:
        return await self.schedule_catalog.revision_schedule(revision)

    async def publish_revision(self, revision: Revision) -> None:
        async with self.session_maker() as session:
            await self._with_session(session)._publish(revision)

    async def resend_day(self, for_date: date) -> int | None:
        async with self.session_maker() as session:
            service = self._with_session(session)
            revision = await service.revisions_dao.get_published(for_date)
            if revision is None:
                return None
            await service.deliveries_dao.reset_for_revision(revision.id, (DeliveryKind.DM, DeliveryKind.CHAT))
            await session.commit()
            await service._publish(revision, force_all_groups=True)
            return revision.id

    async def withdraw_day(self, for_date: date) -> None:
        async with self.session_maker() as session:
            await self._with_session(session)._withdraw(for_date)

    async def _withdraw(self, for_date: date) -> None:
        if await self.revisions_dao.get_published(for_date) is not None:
            return
        removed = 0
        for message in await self.sent_messages_dao.get_by_date(for_date):
            if message.chat_id == self.creator_id:
                continue
            await self.sender.delete_message(message.chat_id, message.message_id)
            await self.sent_messages_dao.remove(message.id)
            await self.session.commit()
            removed += 1
            await asyncio.sleep(self.config.send_delay_seconds)
        if removed:
            self._events.info(
                "🙈 Расписание на %s скрыто: удалено сообщений %s",
                for_date.strftime("%d.%m.%Y"), removed,
            )

    def _with_session(self, session: AsyncSession) -> "BroadcastService":
        return BroadcastService(
            self.sender, session, self.session_maker,
            UsersDAO(session), GroupChatsDAO(session), ChannelsDAO(session),
            StudyGroupsDAO(session),
            RevisionsDAO(session, KnownTeachersDAO(session)),
            SentMessagesDAO(session), DeliveriesDAO(session),
            self.notifier, self.config, self.timing, self.creator_id,
            self.sheets_client,
            SheetsService(SheetSourcesDAO(session), self.sheets_client)
            if self.sheets_client
            else None,
        )

    async def _publish(self, revision: Revision, force_all_groups: bool = False) -> None:
        started = monotonic()
        day = await self.revision_schedule(revision)
        if force_all_groups:
            changed = set(day.by_group)
        else:
            changed = _changed_groups(revision, day)

        if force_all_groups:
            changed_teachers = {
                lesson.teacher
                for lessons in day.by_group.values()
                for lesson in lessons
                if lesson.teacher
            }
        else:
            changed_teachers = await self.teacher_changes.changed_teachers(revision, day)

        audience = select_broadcast_audience(
            await self.channels_dao.get_enabled(),
            await self.group_chats_dao.get_active(),
            await self.users_dao.get_all(),
            changed,
            changed_teachers,
        )
        recipients = audience.recipients

        await self.deliveries_dao.ensure(revision.id, recipients)
        await self.session.commit()

        planned = audience.planned
        self._events.info(
            "📬 Ревизия #%s на %s: рассылаю — каналов %s, групповых чатов %s, юзеров %s (группы %s)",
            revision.id, revision.for_date.strftime("%d.%m.%Y"),
            planned[DeliveryKind.CHANNEL], planned[DeliveryKind.CHAT], planned[DeliveryKind.DM], sorted(changed),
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
        failed = sum(f for _, f in stats.values())
        total_age = int((datetime.now(timezone.utc) - revision.detected_at).total_seconds())
        self._events.info(
            "📤 Ревизия #%s на %s опубликована: каналов %s, чатов %s, юзеров %s%s — рассылка %.1f с, %s с после обнаружения",
            revision.id, revision.for_date.strftime("%d.%m.%Y"),
            stats[DeliveryKind.CHANNEL][0], stats[DeliveryKind.CHAT][0], stats[DeliveryKind.DM][0],
            f", ошибок {failed} (каналов {stats[DeliveryKind.CHANNEL][1]}, чатов {stats[DeliveryKind.CHAT][1]}, юзеров {stats[DeliveryKind.DM][1]})" if failed else "",
            monotonic() - started, total_age,
        )
        try:
            await self.notifier.notify_revision_report(
                PublishReport(
                    revision=revision,
                    seconds=monotonic() - started,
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


    async def drop_user_group_messages(self, user_id: int, group_id: int) -> None:
        await self.direct_delivery.drop_group_messages(user_id, group_id)

    async def deliver_to_chat(
        self, chat: GroupChat, for_date: date, day: DaySchedule | None = None
    ) -> GroupChatDeliveryResult:
        day = day or await self.day_schedule(for_date)
        groups = [g for g in chat.study_groups if g in day.by_group]
        if not groups:
            return GroupChatDeliveryResult.EMPTY
        revision = await self.revisions_dao.get_published(for_date)
        result, _ = await self.group_chat_delivery.deliver(
            chat, for_date, day, revision, groups
        )
        return result
