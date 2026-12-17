from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum


class RevisionKind(StrEnum):
    NEW = "new"
    EDIT = "edit"


class RevisionStatus(StrEnum):
    SETTLING = "settling"
    ANOMALY_REVIEW = "anomaly_review"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    PUBLISHED = "published"
    HIDDEN = "hidden"
    REJECTED = "rejected"


@dataclass(frozen=True)
class LessonDiffFacts:
    subject: str | None
    teacher: str | None
    audience: str | None
    source_time: time | None
    start: int | None = None
    end: int | None = None


@dataclass(frozen=True)
class LessonDiffLine:
    position: int | None
    subgroup: int | None
    old: LessonDiffFacts | None
    new: LessonDiffFacts | None


@dataclass(frozen=True)
class GroupDiffLine:
    old_count: int | None
    new_count: int | None


@dataclass(frozen=True)
class BaseAudienceDiffLine:
    old: str | None
    new: str | None


DiffLine = LessonDiffLine | GroupDiffLine | BaseAudienceDiffLine


@dataclass
class Revision:
    id: int
    for_date: date
    weekday: int
    header: str | None
    content_hash: str | None
    group_hashes: dict[int, str]
    base_audiences: dict[int, str]
    kind: RevisionKind
    changed_groups: list[int]
    diff: dict[int, list[DiffLine]]
    parent_revision_id: int | None
    status: RevisionStatus
    stable_polls: int
    detected_at: datetime
    settled_at: datetime | None
    published_at: datetime | None
    anomaly_reported_at: datetime | None = None
