from dataclasses import dataclass


@dataclass(frozen=True)
class ChatInspection:
    linked_chat_id: int | None


@dataclass(frozen=True)
class StudyGroupUsage:
    revision_entries: int
    user_subscriptions: int
    main_group_users: int
    group_chats: int

    @property
    def used(self) -> bool:
        return bool(
            self.revision_entries
            or self.user_subscriptions
            or self.main_group_users
            or self.group_chats
        )
