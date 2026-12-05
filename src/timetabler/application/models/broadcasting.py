from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from timetabler.domain.revisions import Revision


class DeliveryKind(StrEnum):
    CHANNEL = "channel"
    CHAT = "chat"
    DM = "dm"


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class GroupChatDeliveryResult(StrEnum):
    SENT = "sent"
    EMPTY = "empty"
    FAILED = "failed"


@dataclass
class PublishReport:
    revision: Revision
    seconds: float
    age_seconds: int
    channels: tuple[int, int]
    chats: tuple[int, int]
    users: tuple[int, int]

    @property
    def failed(self) -> int:
        return self.channels[1] + self.chats[1] + self.users[1]


@dataclass
class SentMessage:
    id: int
    revision_id: int | None
    for_date: date
    chat_id: int
    message_id: int
    kind: DeliveryKind
    groups: list[str]
    sent_at: datetime


@dataclass
class Delivery:
    id: int
    revision_id: int
    kind: DeliveryKind
    chat_id: int
    status: DeliveryStatus
    sent_at: datetime | None
    error: str | None = None


@dataclass
class FailedDelivery:
    id: int
    kind: DeliveryKind
    chat_id: int
    error: str | None
    sent_at: datetime | None
    for_date: date | None


class DeliveryErrorFilter(StrEnum):
    ALL = "all"
    BLOCKED = "blocked"
    OTHER = "other"


@dataclass(frozen=True)
class DeliveryErrorView:
    id: int
    kind: DeliveryKind
    chat_id: int
    error: str | None
    sent_at: datetime | None
    for_date: date | None
    blocked: bool
    username: str | None = None
    user_exists: bool = False


@dataclass(frozen=True)
class DeliveryErrorDashboard:
    rows: list[DeliveryErrorView]
    filter: DeliveryErrorFilter
    total_count: int
    blocked_count: int
    other_count: int


@dataclass
class ScheduledBroadcast:
    id: int
    label: str
    src_chat_id: int
    src_message_ids: list[int]
    run_at: datetime
    user_ids: list[int]
    chat_ids: list[int]
