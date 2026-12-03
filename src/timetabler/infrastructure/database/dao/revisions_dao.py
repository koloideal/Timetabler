from dataclasses import asdict
from datetime import date, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.domain.schemas import (
    DiffLine,
    ParsedTimetable,
    ResolvedLesson,
    Revision,
    TimetableEntry,
)
from timetabler.infrastructure.database.dao.known_teachers_dao import (
    KnownTeachersDAO,
)
from timetabler.infrastructure.database.models import (
    TimetableRevision as OrmRevision,
)
from timetabler.infrastructure.database.models import (
    TimetableRevisionEntry as OrmEntry,
)


def _serialize_diff(diff: dict[int, list[DiffLine]]) -> dict[str, list[dict[str, str | None]]]:
    return {str(g): [asdict(line) for line in lines] for g, lines in diff.items()}


def _deserialize_diff(raw: dict[str, list[dict[str, str | None]]]) -> dict[int, list[DiffLine]]:
    def to_line(item: dict[str, str | None]) -> DiffLine:
        return DiffLine(
            pos=str(item.get("pos", "—")),
            old=item.get("old"),
            new=item.get("new"),
        )

    return {
        int(g): [to_line(item) for item in lines] for g, lines in raw.items()
    }


class RevisionsDAO:
    def __init__(
        self, session: AsyncSession, known_teachers: KnownTeachersDAO
    ) -> None:
        self.session = session
        self._known_teachers = known_teachers

    async def get_by_id(self, revision_id: int) -> Revision | None:
        query = select(OrmRevision).where(OrmRevision.id == revision_id)
        result = await self.session.execute(query)
        orm_rev = result.scalar_one_or_none()

        if orm_rev:
            return self._map_to_domain(orm_rev)

        return None

    async def get_published(self, for_date: date) -> Revision | None:
        return await self._latest(for_date, "published")

    async def get_latest_published(self) -> Revision | None:
        query = (
            select(OrmRevision)
            .where(OrmRevision.status == "published")
            .order_by(OrmRevision.id.desc())
            .limit(1)
        )
        result = await self.session.execute(query)
        orm_rev = result.scalar_one_or_none()

        if orm_rev:
            return self._map_to_domain(orm_rev)

        return None

    async def median_latency_since(self, cutoff: datetime) -> float | None:
        latency = func.extract(
            "epoch", OrmRevision.published_at - OrmRevision.detected_at
        )
        query = (
            select(func.percentile_cont(0.5).within_group(latency))
            .where(
                OrmRevision.status == "published",
                OrmRevision.published_at >= cutoff,
            )
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def count_published(self, for_date: date) -> int:
        query = (
            select(func.count(OrmRevision.id))
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == "published",
            )
        )
        result = await self.session.execute(query)
        return int(result.scalar_one())

    async def get_hidden(self, for_date: date) -> Revision | None:
        return await self._latest(for_date, "hidden")

    async def hide_published(self, for_date: date) -> list[Revision]:
        stmt = (
            update(OrmRevision)
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == "published",
            )
            .values(status="hidden")
            .returning(OrmRevision)
        )
        result = await self.session.execute(stmt)
        hidden = [self._map_to_domain(r) for r in result.scalars().all()]
        await self.session.flush()
        return hidden

    async def get_hidden_dates(self, since: date) -> list[date]:
        published = select(OrmRevision.for_date).where(OrmRevision.status == "published")
        query = (
            select(OrmRevision.for_date)
            .where(
                OrmRevision.status == "hidden",
                OrmRevision.for_date >= since,
                OrmRevision.for_date.not_in(published),
            )
            .distinct()
            .order_by(OrmRevision.for_date)
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def _latest(self, for_date: date, status: str) -> Revision | None:
        query = (
            select(OrmRevision)
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == status,
            )
            .order_by(OrmRevision.id.desc())
            .limit(1)
        )
        result = await self.session.execute(query)
        orm_rev = result.scalar_one_or_none()

        if orm_rev:
            return self._map_to_domain(orm_rev)

        return None

    async def get_settling(self, for_date: date) -> Revision | None:
        query = (
            select(OrmRevision)
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == "settling",
            )
            .order_by(OrmRevision.id.desc())
            .limit(1)
        )
        result = await self.session.execute(query)
        orm_rev = result.scalar_one_or_none()

        if orm_rev:
            return self._map_to_domain(orm_rev)

        return None

    async def get_by_status(self, status: str) -> list[Revision]:
        query = select(OrmRevision).where(OrmRevision.status == status).order_by(OrmRevision.id)
        result = await self.session.execute(query)
        return [self._map_to_domain(r) for r in result.scalars().all()]

    async def create(
        self,
        *,
        for_date: date,
        header: str | None,
        content_hash: str,
        group_hashes: dict[int, str],
        kind: str,
        changed_groups: list[int],
        diff: dict[int, list[DiffLine]],
        parent_revision_id: int | None,
        status: str,
        parsed: ParsedTimetable,
    ) -> Revision:
        orm_rev = OrmRevision(
            for_date=for_date,
            weekday=for_date.weekday(),
            header=header,
            content_hash=content_hash,
            group_hashes={str(g): h for g, h in group_hashes.items()},
            base_audiences={str(g): a for g, a in parsed.base_audiences.items()},
            kind=kind,
            changed_groups=changed_groups,
            diff=_serialize_diff(diff),
            parent_revision_id=parent_revision_id,
            status=status,
        )
        self.session.add(orm_rev)
        await self.session.flush()

        entries = parsed.resolved or parsed.entries
        self._insert_entries(orm_rev.id, entries)
        await self._touch_teachers(entries)
        await self.session.flush()

        return self._map_to_domain(orm_rev)

    async def replace_snapshot(
        self,
        revision_id: int,
        *,
        header: str | None,
        content_hash: str,
        group_hashes: dict[int, str],
        kind: str,
        changed_groups: list[int],
        diff: dict[int, list[DiffLine]],
        parent_revision_id: int | None,
        parsed: ParsedTimetable,
    ) -> Revision | None:
        stmt = (
            update(OrmRevision)
            .where(OrmRevision.id == revision_id)
            .values(
                header=header,
                content_hash=content_hash,
                group_hashes={str(g): h for g, h in group_hashes.items()},
                base_audiences={str(g): a for g, a in parsed.base_audiences.items()},
                kind=kind,
                changed_groups=changed_groups,
                diff=_serialize_diff(diff),
                parent_revision_id=parent_revision_id,
                stable_polls=0,
            )
            .returning(OrmRevision)
        )
        result = await self.session.execute(stmt)
        orm_rev = result.scalar_one_or_none()

        if not orm_rev:
            return None

        await self.session.execute(
            delete(OrmEntry).where(OrmEntry.revision_id == revision_id)
        )
        entries = parsed.resolved or parsed.entries
        self._insert_entries(revision_id, entries)
        await self._touch_teachers(entries)
        await self.session.flush()

        return self._map_to_domain(orm_rev)

    async def bump_stable(self, revision_id: int) -> Revision | None:
        stmt = (
            update(OrmRevision)
            .where(OrmRevision.id == revision_id)
            .values(stable_polls=OrmRevision.stable_polls + 1)
            .returning(OrmRevision)
        )
        result = await self.session.execute(stmt)
        orm_rev = result.scalar_one_or_none()

        if not orm_rev:
            return None

        return self._map_to_domain(orm_rev)

    async def update_fields(self, revision_id: int, **values: Any) -> Revision | None:
        stmt = (
            update(OrmRevision)
            .where(OrmRevision.id == revision_id)
            .values(**values)
            .returning(OrmRevision)
        )
        result = await self.session.execute(stmt)
        orm_rev = result.scalar_one_or_none()

        if not orm_rev:
            return None

        return self._map_to_domain(orm_rev)

    async def get_entries(self, revision_id: int) -> list[ResolvedLesson]:
        rev = await self.get_by_id(revision_id)
        if not rev:
            return []
        query = (
            select(OrmEntry)
            .where(OrmEntry.revision_id == revision_id)
            .order_by(OrmEntry.study_group_id, OrmEntry.ordinal, OrmEntry.position)
        )
        result = await self.session.execute(query)
        return [
            ResolvedLesson(
                group_id=e.study_group_id,
                date=rev.for_date,
                position=e.position,
                subgroup=e.subgroup,
                ordinal=e.ordinal or 0,
                slot=e.slot,
                half=e.half or "full",
                start=e.start_sec,
                end=e.end_sec,
                kind=e.kind or "lesson",
                subject=e.subject,
                teacher=e.teacher,
                audience=e.audience,
                flags=frozenset(e.flags or []),
                source_time=e.starts_at,
            )
            for e in result.scalars().all()
        ]

    async def latest_group_ids(self) -> list[int]:
        latest_id = await self.session.scalar(
            select(OrmRevision.id)
            .where(OrmRevision.status != "rejected")
            .order_by(OrmRevision.id.desc())
            .limit(1)
        )
        if latest_id is None:
            return []
        query = (
            select(OrmEntry.study_group_id)
            .where(OrmEntry.revision_id == latest_id)
            .distinct()
            .order_by(OrmEntry.study_group_id)
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def remove(self, revision_id: int) -> bool:
        stmt = delete(OrmRevision).where(OrmRevision.id == revision_id)
        result = await self.session.execute(stmt)
        assert isinstance(result, CursorResult)
        return result.rowcount > 0

    async def _touch_teachers(self, entries: list[TimetableEntry] | list[ResolvedLesson]) -> None:
        await self._known_teachers.touch(
            e.teacher for e in entries if e.teacher is not None
        )

    def _insert_entries(self, revision_id: int, entries: list[TimetableEntry] | list[ResolvedLesson]) -> None:
        for entry in entries:
            if isinstance(entry, ResolvedLesson):
                fields = {
                    "starts_at": entry.source_time, "ordinal": entry.ordinal,
                    "slot": entry.slot, "half": entry.half,
                    "start_sec": entry.start, "end_sec": entry.end,
                    "kind": entry.kind, "flags": sorted(entry.flags),
                }
            else:
                fields = {
                    "starts_at": entry.starts_at, "ordinal": None,
                    "slot": None, "half": None, "start_sec": None,
                    "end_sec": None, "kind": None, "flags": [],
                }
            self.session.add(
                OrmEntry(
                    revision_id=revision_id,
                    study_group_id=entry.group_id,
                    position=entry.position,
                    subject=entry.subject,
                    teacher=entry.teacher,
                    audience=entry.audience,
                    subgroup=entry.subgroup,
                    **fields,
                )
            )

    @staticmethod
    def _map_to_domain(orm_rev: OrmRevision) -> Revision:
        return Revision(
            id=orm_rev.id,
            for_date=orm_rev.for_date,
            weekday=orm_rev.weekday,
            header=orm_rev.header,
            content_hash=orm_rev.content_hash,
            group_hashes={int(g): h for g, h in (orm_rev.group_hashes or {}).items()},
            base_audiences={int(g): a for g, a in (orm_rev.base_audiences or {}).items()},
            kind=orm_rev.kind,
            changed_groups=[int(g) for g in (orm_rev.changed_groups or [])],
            diff=_deserialize_diff(orm_rev.diff or {}),
            parent_revision_id=orm_rev.parent_revision_id,
            status=orm_rev.status,
            stable_polls=orm_rev.stable_polls,
            detected_at=orm_rev.detected_at,
            settled_at=orm_rev.settled_at,
            published_at=orm_rev.published_at,
        )
