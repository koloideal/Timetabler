from datetime import date

from timetabler.application.config import RevisionsConfig
from timetabler.application.models import (
    ChatDeliveryDisabledNotice,
    ChatPinDisabledNotice,
    DeliveryKind,
    GroupChatDeliveryResult,
)
from timetabler.application.ports import GroupChatScheduleSender
from timetabler.application.ports.repositories import (
    GroupChatConfigurationRepository,
    GroupChatLifecycleRepository,
    SentMessageRepository,
)
from timetabler.domain.recipients import GroupChat, GroupChatStatus
from timetabler.domain.revisions import Revision
from timetabler.domain.schedule import DaySchedule


class GroupChatDeliveryService:
    def __init__(
        self,
        sender: GroupChatScheduleSender,
        lifecycle: GroupChatLifecycleRepository,
        configuration: GroupChatConfigurationRepository,
        sent_messages_dao: SentMessageRepository,
        config: RevisionsConfig,
    ) -> None:
        self.sender = sender
        self.lifecycle = lifecycle
        self.configuration = configuration
        self.sent_messages_dao = sent_messages_dao
        self.config = config

    async def publish_revision(
        self,
        chat: GroupChat,
        revision: Revision,
        day: DaySchedule,
        changed: set[int],
    ) -> tuple[bool, str | None]:
        relevant = [group_id for group_id in chat.study_groups if group_id in changed]
        if not relevant:
            return True, None
        already_sent = {
            int(group_id)
            for message in await self.sent_messages_dao.get_for_revision(
                revision.id, chat.chat_id
            )
            for group_id in message.groups
        }
        to_send = [
            group_id
            for group_id in relevant
            if group_id in day.by_group and group_id not in already_sent
        ]
        result, error = await self.deliver(
            chat,
            revision.for_date,
            day,
            revision,
            to_send,
            cleanup_groups=relevant,
        )
        return result != GroupChatDeliveryResult.FAILED, (
            error if result == GroupChatDeliveryResult.FAILED else None
        )

    async def deliver(
        self,
        chat: GroupChat,
        for_date: date,
        day: DaySchedule,
        revision: Revision | None,
        group_ids: list[int],
        cleanup_groups: list[int] | None = None,
    ) -> tuple[GroupChatDeliveryResult, str | None]:
        message_ids = []
        for group_id in group_ids:
            delivery = await self.sender.send_chat_schedule(
                chat.chat_id, for_date, day, group_id
            )
            if delivery.migrate_to is not None:
                moved = await self.lifecycle.update_chat_id(
                    chat.chat_id, delivery.migrate_to
                )
                if moved is None:
                    await self.disable_chat(chat)
                    return GroupChatDeliveryResult.FAILED, "chat migrate failed"
                chat = moved
                delivery = await self.sender.send_chat_schedule(
                    chat.chat_id, for_date, day, group_id
                )
            if delivery.forbidden or delivery.migrate_to is not None:
                await self.disable_chat(chat)
                return GroupChatDeliveryResult.FAILED, delivery.error or "forbidden"
            if delivery.failed:
                return GroupChatDeliveryResult.FAILED, delivery.error or "send failed"
            if delivery.message_id is None:
                continue
            message_ids.append(delivery.message_id)
            await self.sent_messages_dao.add(
                revision.id if revision else None,
                for_date,
                chat.chat_id,
                delivery.message_id,
                DeliveryKind.CHAT,
                [str(group_id)],
            )
            if revision is not None:
                await self.drop_old_messages(
                    chat.chat_id, for_date, revision, {str(group_id)}, message_ids
                )

        if revision is not None:
            await self.drop_old_messages(
                chat.chat_id,
                for_date,
                revision,
                {
                    str(group_id)
                    for group_id in (
                        cleanup_groups if cleanup_groups is not None else group_ids
                    )
                },
                message_ids,
            )

        if not message_ids:
            return GroupChatDeliveryResult.EMPTY, None

        await self.apply_pins(chat, message_ids)
        return GroupChatDeliveryResult.SENT, None

    async def drop_old_messages(
        self,
        chat_id: int,
        for_date: date,
        revision: Revision,
        groups: set[str],
        keep_ids: list[int],
    ) -> None:
        for old in await self.sent_messages_dao.get_for_day(chat_id, for_date):
            if old.revision_id == revision.id or old.message_id in keep_ids:
                continue
            if not groups & set(old.groups):
                continue
            await self.sender.delete_message(chat_id, old.message_id)
            await self.sent_messages_dao.remove(old.id)

    async def apply_pins(self, chat: GroupChat, message_ids: list[int]) -> None:
        if not chat.pin_enabled:
            return
        pinned: list[int] = []
        for message_id in message_ids:
            if not await self.sender.pin_chat_message(chat.chat_id, message_id):
                for pinned_id in pinned:
                    await self.sender.unpin_chat_message(chat.chat_id, pinned_id)
                await self.disable_pin(chat)
                return
            pinned.append(message_id)
        for old_id in chat.pinned_message_ids:
            if old_id not in pinned:
                await self.sender.unpin_chat_message(chat.chat_id, old_id)
        await self.configuration.set_pinned_messages(chat.chat_id, pinned)

    async def disable_pin(self, chat: GroupChat) -> None:
        await self.configuration.set_pin_enabled(chat.chat_id, False)
        notify_id = chat.configured_by_user_id or chat.added_by_user_id
        if notify_id:
            await self.sender.send_recipient_notice(
                notify_id,
                ChatPinDisabledNotice(str(chat.title or chat.chat_id)),
            )

    async def disable_chat(self, chat: GroupChat) -> None:
        await self.lifecycle.set_status(chat.chat_id, GroupChatStatus.DISABLED)
        notify_id = chat.configured_by_user_id or chat.added_by_user_id
        if notify_id:
            await self.sender.send_recipient_notice(
                notify_id,
                ChatDeliveryDisabledNotice(str(chat.title or chat.chat_id)),
            )
