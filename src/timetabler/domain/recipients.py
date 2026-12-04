from dataclasses import dataclass
from datetime import datetime


@dataclass
class Channel:
    chat_id: int
    title: str | None
    status: str
    created_at: datetime


@dataclass
class GroupChat:
    chat_id: int
    title: str | None
    status: str
    study_groups: list[int]
    pin_enabled: bool
    pinned_message_ids: list[int]
    added_by_user_id: int | None
    configured_by_user_id: int | None
    created_at: datetime
