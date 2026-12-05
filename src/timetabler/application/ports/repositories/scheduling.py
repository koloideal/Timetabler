from datetime import date, datetime
from typing import Protocol

from timetabler.application.models import (
    Delivery,
    DeliveryKind,
    DeliveryStatus,
    FailedDelivery,
    SentMessage,
    SheetSource,
)
from timetabler.domain.revisions import DiffLine, Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import ResolvedLesson, ResolvedTimetable


class RevisionReadRepository(Protocol):
    async def get_by_id(self, revision_id: int) -> Revision | None: ...

    async def get_published(self, for_date: date) -> Revision | None: ...

    async def get_latest_published(self) -> Revision | None: ...

    async def median_latency_since(self, cutoff: datetime) -> float | None: ...

    async def count_published(self, for_date: date) -> int: ...

    async def get_hidden(self, for_date: date) -> Revision | None: ...

    async def get_hidden_dates(self, since: date) -> list[date]: ...

    async def get_settling(self, for_date: date) -> Revision | None: ...

    async def get_by_status(self, status: RevisionStatus) -> list[Revision]: ...

    async def get_entries(self, revision_id: int) -> list[ResolvedLesson]: ...

    async def latest_group_ids(self) -> list[int]: ...


class RevisionWriteRepository(Protocol):
    async def hide_published(self, for_date: date) -> list[Revision]: ...

    async def create(
        self,
        *,
        for_date: date,
        header: str | None,
        content_hash: str,
        group_hashes: dict[int, str],
        kind: RevisionKind,
        changed_groups: list[int],
        diff: dict[int, list[DiffLine]],
        parent_revision_id: int | None,
        status: RevisionStatus,
        snapshot: ResolvedTimetable,
    ) -> Revision: ...

    async def replace_snapshot(
        self,
        revision_id: int,
        *,
        header: str | None,
        content_hash: str,
        group_hashes: dict[int, str],
        kind: RevisionKind,
        changed_groups: list[int],
        diff: dict[int, list[DiffLine]],
        parent_revision_id: int | None,
        snapshot: ResolvedTimetable,
    ) -> Revision | None: ...

    async def bump_stable(self, revision_id: int) -> Revision | None: ...

    async def mark_settled(self, revision_id: int, settled_at: datetime) -> Revision | None: ...

    async def mark_pending_approval(self, revision_id: int) -> Revision | None: ...

    async def mark_approved(self, revision_id: int) -> Revision | None: ...

    async def mark_rejected(self, revision_id: int) -> Revision | None: ...

    async def mark_published(self, revision_id: int, published_at: datetime) -> Revision | None: ...

    async def remove(self, revision_id: int) -> bool: ...


class SentMessageRepository(Protocol):
    async def get_for_day(self, chat_id: int, for_date: date) -> list[SentMessage]: ...

    async def get_by_date(self, for_date: date) -> list[SentMessage]: ...

    async def get_for_user_group(self, chat_id: int, group: str) -> list[SentMessage]: ...

    async def get_for_revision(self, revision_id: int, chat_id: int) -> list[SentMessage]: ...

    async def add(
        self,
        revision_id: int | None,
        for_date: date,
        chat_id: int,
        message_id: int,
        kind: DeliveryKind,
        groups: list[str],
    ) -> SentMessage: ...

    async def set_revision(self, row_id: int, revision_id: int) -> None: ...

    async def delete_before(self, cutoff: date) -> int: ...

    async def remove(self, row_id: int) -> None: ...


class DeliveryRepository(Protocol):
    async def ensure(self, revision_id: int, recipients: list[tuple[DeliveryKind, int]]) -> None: ...

    async def get_pending(self, revision_id: int) -> list[Delivery]: ...

    async def set_status(
        self, delivery_id: int, status: DeliveryStatus, error: str | None = None
    ) -> None: ...

    async def reset_for_revision(
        self, revision_id: int, kinds: tuple[DeliveryKind, ...]
    ) -> int: ...

    async def delete_before(self, cutoff: datetime) -> int: ...

    async def failed_since(self, cutoff: datetime) -> int: ...

    async def recent_failed(self, limit: int = 50) -> list[FailedDelivery]: ...

    async def get_failed(self, delivery_id: int) -> FailedDelivery | None: ...

    async def delete(self, delivery_id: int) -> bool: ...


class SheetSourceRepository(Protocol):
    async def get_by_weekday(self, weekday: int) -> SheetSource | None: ...

    async def get_all(self) -> list[SheetSource]: ...

    async def set_spreadsheet(self, weekday: int, spreadsheet_id: str | None) -> None: ...

    async def set_last_header(self, weekday: int, last_header: str) -> None: ...

    async def set_last_hash(self, weekday: int, last_hash: str) -> None: ...
