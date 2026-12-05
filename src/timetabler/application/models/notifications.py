from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from timetabler.domain.users import UserRole


class FeedbackReplyStatus(StrEnum):
    SENT = "sent"
    NO_TARGET = "no_target"
    FAILED = "failed"


@dataclass(frozen=True)
class FeedbackReplyResult:
    status: FeedbackReplyStatus
    error: str | None = None


@dataclass(frozen=True)
class FeedbackNotice:
    user_id: int
    username: str | None
    role: UserRole | None
    groups: tuple[int, ...]
    teachers: tuple[str, ...]


@dataclass(frozen=True)
class NoticeButton:
    text: str
    callback_data: str


@dataclass(frozen=True)
class ChatDeliveryDisabledNotice:
    title: str


@dataclass(frozen=True)
class ChatPinDisabledNotice:
    title: str


RecipientNotice = ChatDeliveryDisabledNotice | ChatPinDisabledNotice


@dataclass(frozen=True)
class RevisionXlsxDocument:
    content: bytes
    filename: str
    for_date: date
    updated_at: datetime
    change_number: int


@dataclass(frozen=True)
class BroadcastReport:
    job_id: int
    audience_label: str
    sent: int
    total: int
    blocked: int
    failed: int
    skipped: int
    seconds: float
    cancelled: bool


@dataclass(frozen=True)
class ChannelPendingNotice:
    chat_id: int
    title: str
    added_by: str | None
