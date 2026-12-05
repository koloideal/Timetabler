import logging

from timetabler.application.models import DeliveryKind, SentMessage
from timetabler.application.ports import DirectMessageScheduleSender
from timetabler.application.ports.repositories import (
    SentMessageRepository,
    UserDeliveryStateRepository,
    UserLookupRepository,
)
from timetabler.application.scheduling.browse import lessons_for_teacher
from timetabler.domain.revisions import Revision, RevisionKind
from timetabler.domain.schedule import DaySchedule


class DirectMessageDeliveryService:
    def __init__(
        self,
        sender: DirectMessageScheduleSender,
        users_dao: UserLookupRepository,
        delivery_states: UserDeliveryStateRepository,
        sent_messages_dao: SentMessageRepository,
    ) -> None:
        self.sender = sender
        self.users_dao = users_dao
        self.delivery_states = delivery_states
        self.sent_messages_dao = sent_messages_dao
        self._events = logging.getLogger("events")

    async def publish_revision(
        self,
        user_id: int,
        revision: Revision,
        day: DaySchedule,
        changed: set[int],
        changed_teachers: set[str] | None = None,
    ) -> tuple[bool, str | None]:
        user = await self.users_dao.get_by_id(user_id)
        if user is None:
            return False, "user not found"

        relevant = [group_id for group_id in sorted(changed) if group_id in user.groups]
        needed = [group_id for group_id in relevant if group_id in day.by_group]
        sent_for_revision = await self.sent_messages_dao.get_for_revision(
            revision.id, user_id
        )
        already = {
            int(group_id)
            for message in sent_for_revision
            for group_id in message.groups
            if not group_id.startswith("t:")
        }
        already_teacher_keys = {
            group_id
            for message in sent_for_revision
            for group_id in message.groups
            if group_id.startswith("t:")
        }
        previous = [
            message
            for message in await self.sent_messages_dao.get_for_day(
                user_id, revision.for_date
            )
            if message.revision_id != revision.id
        ]
        dropped: set[int] = set()
        ok = True
        first_error: str | None = None

        for group_id in needed:
            if group_id in already:
                continue
            delivery = await self.sender.send_group_schedule(
                user_id,
                revision.for_date,
                day,
                group_id,
                mode=user.mode_for(group_id),
                silent=not user.notifications_enabled,
                diff_lines=(
                    revision.diff.get(group_id)
                    if revision.kind == RevisionKind.EDIT
                    else None
                ),
            )
            if delivery.forbidden:
                await self.mark_blocked(user_id)
            if delivery.message_id is None:
                ok = False
                first_error = first_error or self.delivery_error(delivery.error, delivery.forbidden)
                continue
            await self.sent_messages_dao.add(
                revision.id,
                revision.for_date,
                user_id,
                delivery.message_id,
                DeliveryKind.DM,
                [str(group_id)],
            )
            await self.drop_old_key(user_id, str(group_id), previous, dropped)

        for group_id in relevant:
            if group_id not in day.by_group:
                await self.drop_old_key(user_id, str(group_id), previous, dropped)

        for teacher in sorted(
            teacher
            for teacher in (changed_teachers or set())
            if teacher in user.teachers
        ):
            key = f"t:{teacher}"
            if key in already_teacher_keys:
                continue
            if not lessons_for_teacher(day, teacher):
                await self.drop_old_key(user_id, key, previous, dropped)
                continue
            delivery = await self.sender.send_teacher_schedule(
                user_id,
                revision.for_date,
                day,
                teacher,
                silent=not user.notifications_enabled,
            )
            if delivery.forbidden:
                await self.mark_blocked(user_id)
            if delivery.message_id is None:
                ok = False
                first_error = first_error or self.delivery_error(delivery.error, delivery.forbidden)
                continue
            await self.sent_messages_dao.add(
                revision.id,
                revision.for_date,
                user_id,
                delivery.message_id,
                DeliveryKind.DM,
                [key],
            )
            await self.drop_old_key(user_id, key, previous, dropped)

        return ok, first_error

    async def drop_group_messages(self, user_id: int, group_id: int) -> None:
        for message in await self.sent_messages_dao.get_for_user_group(
            user_id, str(group_id)
        ):
            await self.sender.delete_message(user_id, message.message_id)
            await self.sent_messages_dao.remove(message.id)

    async def drop_old_key(
        self,
        user_id: int,
        key: str,
        previous: list[SentMessage],
        dropped: set[int],
    ) -> None:
        for old in previous:
            if old.id in dropped or key not in old.groups:
                continue
            dropped.add(old.id)
            await self.sender.delete_message(user_id, old.message_id)
            await self.sent_messages_dao.remove(old.id)

    async def mark_blocked(self, user_id: int) -> None:
        await self.delivery_states.set_bot_blocked(user_id, True)
        self._events.info(
            "🚫 Юзер %s заблокировал бота — исключён из рассылок", user_id
        )

    def delivery_error(self, error: str | None, forbidden: bool) -> str | None:
        if error:
            return error
        if forbidden:
            return "bot blocked by user"
        return None
