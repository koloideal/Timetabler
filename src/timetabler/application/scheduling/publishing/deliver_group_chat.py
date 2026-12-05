from datetime import date

from timetabler.application.models import GroupChatDeliveryResult
from timetabler.application.ports.repositories import RevisionReadRepository
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.publishing.group_chat_delivery import GroupChatDeliveryService
from timetabler.domain.recipients import GroupChat
from timetabler.domain.schedule import DaySchedule


class DeliverGroupChat:
    def __init__(
        self,
        schedule_catalog: ScheduleCatalog,
        revisions_dao: RevisionReadRepository,
        group_chat_delivery: GroupChatDeliveryService,
    ) -> None:
        self.schedule_catalog = schedule_catalog
        self.revisions_dao = revisions_dao
        self.group_chat_delivery = group_chat_delivery

    async def execute(
        self, chat: GroupChat, for_date: date, day: DaySchedule | None = None
    ) -> GroupChatDeliveryResult:
        day = day or await self.schedule_catalog.day_schedule(for_date)
        groups = [group_id for group_id in chat.study_groups if group_id in day.by_group]
        if not groups:
            return GroupChatDeliveryResult.EMPTY
        revision = await self.revisions_dao.get_published(for_date)
        result, _ = await self.group_chat_delivery.deliver(
            chat, for_date, day, revision, groups
        )
        return result
