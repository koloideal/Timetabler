from dataclasses import dataclass

from timetabler.application.models import DeliveryKind
from timetabler.domain.recipients import Channel, GroupChat
from timetabler.domain.users import User


@dataclass(frozen=True)
class BroadcastAudience:
    recipients: list[tuple[DeliveryKind, int]]
    group_chats: dict[int, GroupChat]

    @property
    def planned(self) -> dict[DeliveryKind, int]:
        return {
            kind: sum(1 for recipient_kind, _ in self.recipients if recipient_kind == kind)
            for kind in DeliveryKind
        }


def select_broadcast_audience(
    channels: list[Channel],
    group_chats: list[GroupChat],
    users: list[User],
    changed: set[int],
    changed_teachers: set[str],
) -> BroadcastAudience:
    recipients: list[tuple[DeliveryKind, int]] = [
        (DeliveryKind.CHANNEL, channel.chat_id) for channel in channels
    ]
    relevant_chats = {
        chat.chat_id: chat
        for chat in group_chats
        if {group_id for group_id in chat.study_groups if group_id in changed}
    }
    recipients += [(DeliveryKind.CHAT, chat_id) for chat_id in relevant_chats]
    recipients += [
        (DeliveryKind.DM, user.user_id)
        for user in users
        if not user.is_banned
        and not user.bot_blocked
        and (changed & set(user.groups) or changed_teachers & set(user.teachers))
    ]
    return BroadcastAudience(recipients=recipients, group_chats=relevant_chats)
