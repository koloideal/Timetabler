from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ChannelStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DISABLED = "disabled"


class GroupChatStatus(StrEnum):
    ACTIVE = "active"
    NOT_CONFIGURED = "not_configured"
    DISABLED = "disabled"


@dataclass
class Channel:
    chat_id: int
    title: str | None
    status: ChannelStatus
    created_at: datetime


@dataclass
class GroupChat:
    chat_id: int
    title: str | None
    status: GroupChatStatus
    study_groups: list[int]
    pin_enabled: bool
    pinned_message_ids: list[int]
    added_by_user_id: int | None
    configured_by_user_id: int | None
    created_at: datetime
