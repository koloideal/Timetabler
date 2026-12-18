from dataclasses import dataclass, field
from datetime import date, datetime, time
from enum import StrEnum


class LessonKind(StrEnum):
    LESSON = "lesson"
    PE = "pe"
    KUR = "kur"


class LessonHalf(StrEnum):
    FULL = "full"
    A = "a"
    B = "b"


class LessonFlag(StrEnum):
    OFF_GRID = "off_grid"
    NO_SLOT = "no_slot"
    SHIFTED = "shifted"
    CONFLICT = "conflict"


class NowStatusKind(StrEnum):
    EMPTY = "empty"
    BEFORE = "before"
    LESSON = "lesson"
    BREAK = "break"
    DONE = "done"


@dataclass(frozen=True)
class TimetableEntry:
    group_id: int
    date: date
    position: int | None
    subject: str
    teacher: str | None = None
    audience: str | None = None
    starts_at: time | None = None
    subgroup: int | None = None


@dataclass(frozen=True)
class ParsedTimetable:
    entries: list[TimetableEntry] = field(default_factory=list)
    base_audiences: dict[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ResolvedLesson:
    group_id: int
    date: date
    position: int | None
    subgroup: int | None
    ordinal: int
    slot: int | None
    half: LessonHalf
    start: int | None
    end: int | None
    kind: LessonKind
    subject: str
    teacher: str | None
    audience: str | None
    flags: frozenset[LessonFlag]
    source_time: time | None


@dataclass(frozen=True)
class ResolvedTimetable:
    source_entries: list[TimetableEntry]
    lessons: list[ResolvedLesson]
    base_audiences: dict[int, str]


@dataclass(frozen=True)
class DaySchedule:
    by_group: dict[int, list[ResolvedLesson]]
    audiences: dict[int, str]
    group_aliases: dict[int, str | None]
    split: set[int]
    updated_at: datetime | None = None
    hidden: bool = False
    updated_groups: frozenset[int] = frozenset()


@dataclass(frozen=True)
class NowStatus:
    kind: NowStatusKind
    current_subjects: list[str] = field(default_factory=list)
    current_audiences: dict[str, str] = field(default_factory=dict)
    current_slot: int | None = None
    current_end: int | None = None
    next_subjects: list[str] = field(default_factory=list)
    next_audiences: dict[str, str] = field(default_factory=dict)
    next_slot: int | None = None
    next_start: int | None = None
    last_end: int | None = None
