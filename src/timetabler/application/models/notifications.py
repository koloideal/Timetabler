from dataclasses import dataclass
from datetime import date, datetime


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
