from timetabler.application.models import DeliveryKind
from timetabler.application.ports import CreatorNotifier, ScheduleSender
from timetabler.application.ports.repositories import (
    ChannelRepository,
    SentMessageRepository,
)
from timetabler.domain.recipients import ChannelStatus
from timetabler.domain.revisions import Revision
from timetabler.domain.schedule import DaySchedule
from timetabler.infrastructure.config.app import RevisionsConfig


class ChannelDeliveryService:
    def __init__(
        self,
        sender: ScheduleSender,
        channels_dao: ChannelRepository,
        sent_messages_dao: SentMessageRepository,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
    ) -> None:
        self.sender = sender
        self.channels_dao = channels_dao
        self.sent_messages_dao = sent_messages_dao
        self.notifier = notifier
        self.config = config

    async def publish_revision(
        self, chat_id: int, revision: Revision, day: DaySchedule
    ) -> tuple[bool, str | None]:
        if await self.sent_messages_dao.get_for_revision(revision.id, chat_id):
            return True, None

        previous = [
            message
            for message in await self.sent_messages_dao.get_for_day(
                chat_id, revision.for_date
            )
            if message.revision_id != revision.id
        ]
        message_id = await self.sender.send_channel_schedule(
            chat_id, revision.for_date, day
        )
        if message_id is None:
            await self.channels_dao.set_status(chat_id, ChannelStatus.DISABLED)
            await self.notifier.notify_creator(
                self.config.channel_send_failed_text.format(chat_id=chat_id)
            )
            return False, "send failed, channel disabled"
        await self.sent_messages_dao.add(
            revision.id,
            revision.for_date,
            chat_id,
            message_id,
            DeliveryKind.CHANNEL,
            [str(group_id) for group_id in day.by_group],
        )
        for stale in previous:
            await self.sender.delete_message(chat_id, stale.message_id)
            await self.sent_messages_dao.remove(stale.id)
        return True, None
