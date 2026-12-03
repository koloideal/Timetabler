from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Literal


@dataclass
class User:
    user_id: int
    username: str | None
    is_banned: bool
    notifications_enabled: bool
    groups: list[str]
    created_at: datetime
    subgroup_modes: dict[str, str] = field(default_factory=dict)
    role: str | None = None
    self_teacher: str | None = None

    def mode_for(self, group_id: int) -> str:
        return self.subgroup_modes.get(str(group_id), "a")
    pin_enabled: bool = False
    pinned_message_ids: list[int] = field(default_factory=list)
    main_group: int | None = None
    last_seen_at: datetime | None = None
    bot_blocked: bool = False
    teachers: list[str] = field(default_factory=list)
    xlsx_recipient: bool = False
    button_clicks: int = 0
    start_count: int = 0


@dataclass
class UserStats:
    total: int
    banned: int
    notifications_off: int
    new_24h: int
    new_7d: int
    active_24h: int
    active_7d: int
    top_groups: list[tuple[str, int]]
    top_teachers: list[tuple[str, int]] = field(default_factory=list)
    top_active: list[tuple[str, int, int]] = field(default_factory=list)


@dataclass
class DashboardStats:
    users: UserStats
    delivery_errors_7d: int
    median_latency_seconds: float | None
    poller_age_seconds: float | None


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


@dataclass
class ChatMessage:
    id: int
    chat_id: int
    message_id: int
    sent_at: datetime
    from_user_id: int | None
    from_name: str | None
    from_username: str | None
    kind: str
    text: str | None
    file_id: str | None
    file_name: str | None
    file_size: int | None


@dataclass
class StudyGroup:
    group_id: int
    alias: str | None
    created_at: datetime

    @property
    def display_name(self) -> str:
        return f"{self.group_id} — {self.alias}" if self.alias else str(self.group_id)


@dataclass
class TimetableEntry:
    group_id: int
    date: date
    position: int | None
    subject: str
    teacher: str | None = None
    audience: str | None = None
    starts_at: time | None = None
    subgroup: int | None = None


@dataclass
class ParsedTimetable:
    entries: list[TimetableEntry] = field(default_factory=list)
    base_audiences: dict[int, str] = field(default_factory=dict)
    resolved: list["ResolvedLesson"] = field(default_factory=list)


@dataclass
class ResolvedLesson:
    group_id: int
    date: date
    position: int | None
    subgroup: int | None
    ordinal: int
    slot: int | None
    half: str
    start: int | None
    end: int | None
    kind: str
    subject: str
    teacher: str | None
    audience: str | None
    flags: frozenset[str]
    source_time: time | None


@dataclass
class DiffLine:
    pos: str
    old: str | None
    new: str | None


@dataclass
class Revision:
    id: int
    for_date: date
    weekday: int
    header: str | None
    content_hash: str | None
    group_hashes: dict[int, str]
    base_audiences: dict[int, str]
    kind: str
    changed_groups: list[int]
    diff: dict[int, list[DiffLine]]
    parent_revision_id: int | None
    status: str
    stable_polls: int
    detected_at: datetime
    settled_at: datetime | None
    published_at: datetime | None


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


@dataclass
class SheetSource:
    weekday: int
    spreadsheet_id: str | None
    last_header: str | None
    last_hash: str | None


@dataclass
class DaySchedule:
    by_group: dict[int, list[ResolvedLesson]]
    audiences: dict[int, str]
    labels: dict[int, str]
    split: set[int]
    updated_label: str | None = None


@dataclass
class NowStatus:
    kind: Literal["empty", "before", "lesson", "break", "done"]
    current_subjects: list[str] = field(default_factory=list)
    current_audiences: dict[str, str] = field(default_factory=dict)
    current_slot: int | None = None
    current_end: int | None = None
    next_subjects: list[str] = field(default_factory=list)
    next_audiences: dict[str, str] = field(default_factory=dict)
    next_slot: int | None = None
    next_start: int | None = None
    last_end: int | None = None


@dataclass
class SheetsSettings:
    schedule_range: str
    date_cell: str
    poll_interval_seconds: int
    lookahead_poll_seconds: int
    require_confirmation: bool
