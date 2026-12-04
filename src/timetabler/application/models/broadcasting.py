from dataclasses import dataclass
from datetime import date, datetime

from timetabler.domain.revisions import Revision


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
    kind: str
    groups: list[str]
    sent_at: datetime


@dataclass
class Delivery:
    id: int
    revision_id: int
    kind: str
    chat_id: int
    status: str
    sent_at: datetime | None
    error: str | None = None


@dataclass
class FailedDelivery:
    id: int
    kind: str
    chat_id: int
    error: str | None
    sent_at: datetime | None
    for_date: date | None


@dataclass
class ScheduledBroadcast:
    id: int
    label: str
    src_chat_id: int
    src_message_ids: list[int]
    run_at: datetime
    user_ids: list[int]
    chat_ids: list[int]
