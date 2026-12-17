from datetime import date, datetime, time
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    RevisionWriteRepository,
)
from timetabler.domain.revisions import (
    BaseAudienceDiffLine,
    DiffLine,
    GroupDiffLine,
    LessonDiffFacts,
    LessonDiffLine,
    Revision,
    RevisionKind,
    RevisionStatus,
)
from timetabler.domain.schedule import (
    LessonFlag,
    LessonHalf,
    LessonKind,
    ResolvedLesson,
    ResolvedTimetable,
    TimetableEntry,
)
from timetabler.infrastructure.database.dao.base import SqlAlchemyDAO
from timetabler.infrastructure.database.models import TimetableRevision as OrmRevision
from timetabler.infrastructure.database.models import TimetableRevisionEntry as OrmEntry


def _serialize_facts(facts: LessonDiffFacts | None) -> dict[str, Any] | None:
    if facts is None:
        return None
    return {
        "subject": facts.subject,
        "teacher": facts.teacher,
        "audience": facts.audience,
        "source_time": facts.source_time.isoformat() if facts.source_time else None,
        "start": facts.start,
        "end": facts.end,
    }


def _parse_time(value: Any) -> time | None:
    return time.fromisoformat(value) if isinstance(value, str) and value else None


def _parse_facts(raw: Any) -> LessonDiffFacts | None:
    if not isinstance(raw, dict):
        return None
    return LessonDiffFacts(
        subject=raw.get("subject") if isinstance(raw.get("subject"), str) else None,
        teacher=raw.get("teacher") if isinstance(raw.get("teacher"), str) else None,
        audience=raw.get("audience") if isinstance(raw.get("audience"), str) else None,
        source_time=_parse_time(raw.get("source_time")),
        start=raw.get("start") if isinstance(raw.get("start"), int) else None,
        end=raw.get("end") if isinstance(raw.get("end"), int) else None,
    )


def _serialize_diff(diff: dict[int, list[DiffLine]]) -> dict[str, Any]:
    def serialize_line(line: DiffLine) -> dict[str, Any]:
        if isinstance(line, LessonDiffLine):
            return {
                "type": "lesson",
                "position": line.position,
                "subgroup": line.subgroup,
                "old": _serialize_facts(line.old),
                "new": _serialize_facts(line.new),
            }
        if isinstance(line, GroupDiffLine):
            return {
                "type": "group",
                "old_count": line.old_count,
                "new_count": line.new_count,
            }
        if isinstance(line, BaseAudienceDiffLine):
            return {"type": "base_audience", "old": line.old, "new": line.new}
        raise TypeError(f"unknown diff line: {type(line)!r}")

    return {
        "v": 1,
        "groups": {
            str(g): [serialize_line(line) for line in lines]
            for g, lines in diff.items()
        },
    }


def _deserialize_line(item: dict[str, Any]) -> DiffLine:
    line_type = item.get("type")
    if line_type == "lesson":
        position = item.get("position")
        subgroup = item.get("subgroup")
        return LessonDiffLine(
            position=position if isinstance(position, int) else None,
            subgroup=subgroup if isinstance(subgroup, int) else None,
            old=_parse_facts(item.get("old")),
            new=_parse_facts(item.get("new")),
        )
    if line_type == "group":
        old_count = item.get("old_count")
        new_count = item.get("new_count")
        return GroupDiffLine(
            old_count=old_count if isinstance(old_count, int) else None,
            new_count=new_count if isinstance(new_count, int) else None,
        )
    if line_type == "base_audience":
        return BaseAudienceDiffLine(
            old=item.get("old") if isinstance(item.get("old"), str) else None,
            new=item.get("new") if isinstance(item.get("new"), str) else None,
        )
    raise ValueError(f"unsupported serialized diff line: {line_type!r}; run scripts/migrate_revision_diffs.py")


def _deserialize_diff(raw: Any) -> dict[int, list[DiffLine]]:
    if not isinstance(raw, dict):
        return {}
    payload = raw.get("groups")
    if not isinstance(payload, dict):
        payload = raw
    result: dict[int, list[DiffLine]] = {}
    for group_id, lines in payload.items():
        if not isinstance(lines, list):
            continue
        parsed = [
            _deserialize_line(item)
            for item in lines
            if isinstance(item, dict)
        ]
        try:
            result[int(group_id)] = parsed
        except (TypeError, ValueError):
            continue
    return result


class RevisionsDAO(SqlAlchemyDAO, RevisionReadRepository, RevisionWriteRepository):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, revision_id: int) -> Revision | None:
        query = select(OrmRevision).where(OrmRevision.id == revision_id)
        result = await self.execute(query)
        orm_rev = result.scalar_one_or_none()

        if orm_rev:
            return self._map_to_domain(orm_rev)

        return None

    async def get_published(self, for_date: date) -> Revision | None:
        return await self._latest(for_date, RevisionStatus.PUBLISHED)

    async def get_latest_published(self) -> Revision | None:
        query = (
            select(OrmRevision)
            .where(OrmRevision.status == RevisionStatus.PUBLISHED.value)
            .order_by(OrmRevision.id.desc())
            .limit(1)
        )
        result = await self.execute(query)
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
                OrmRevision.status == RevisionStatus.PUBLISHED.value,
                OrmRevision.published_at >= cutoff,
            )
        )
        result = await self.execute(query)
        return result.scalar_one_or_none()

    async def count_published(self, for_date: date) -> int:
        query = (
            select(func.count(OrmRevision.id))
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == RevisionStatus.PUBLISHED.value,
            )
        )
        result = await self.execute(query)
        return int(result.scalar_one())

    async def get_hidden(self, for_date: date) -> Revision | None:
        return await self._latest(for_date, RevisionStatus.HIDDEN)

    async def hide_published(self, for_date: date) -> list[Revision]:
        stmt = (
            update(OrmRevision)
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == RevisionStatus.PUBLISHED.value,
            )
            .values(status=RevisionStatus.HIDDEN.value)
            .returning(OrmRevision)
        )
        result = await self.execute(stmt)
        hidden = [self._map_to_domain(r) for r in result.scalars().all()]
        await self.flush()
        return hidden

    async def get_hidden_dates(self, since: date) -> list[date]:
        published = select(OrmRevision.for_date).where(OrmRevision.status == RevisionStatus.PUBLISHED.value)
        query = (
            select(OrmRevision.for_date)
            .where(
                OrmRevision.status == RevisionStatus.HIDDEN.value,
                OrmRevision.for_date >= since,
                OrmRevision.for_date.not_in(published),
            )
            .distinct()
            .order_by(OrmRevision.for_date)
        )
        result = await self.execute(query)
        return list(result.scalars().all())

    async def _latest(self, for_date: date, status: RevisionStatus) -> Revision | None:
        query = (
            select(OrmRevision)
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == status.value,
            )
            .order_by(OrmRevision.id.desc())
            .limit(1)
        )
        result = await self.execute(query)
        orm_rev = result.scalar_one_or_none()

        if orm_rev:
            return self._map_to_domain(orm_rev)

        return None

    async def get_settling(self, for_date: date) -> Revision | None:
        query = (
            select(OrmRevision)
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == RevisionStatus.SETTLING.value,
            )
            .order_by(OrmRevision.id.desc())
            .limit(1)
        )
        result = await self.execute(query)
        orm_rev = result.scalar_one_or_none()

        if orm_rev:
            return self._map_to_domain(orm_rev)

        return None

    async def get_anomaly_review(self, for_date: date) -> Revision | None:
        query = (
            select(OrmRevision)
            .where(
                OrmRevision.for_date == for_date,
                OrmRevision.status == RevisionStatus.ANOMALY_REVIEW.value,
            )
            .order_by(OrmRevision.id.desc())
            .limit(1)
        )
        result = await self.execute(query)
        orm_rev = result.scalar_one_or_none()

        if orm_rev:
            return self._map_to_domain(orm_rev)

        return None

    async def get_by_status(self, status: RevisionStatus) -> list[Revision]:
        query = select(OrmRevision).where(OrmRevision.status == status.value).order_by(OrmRevision.id)
        result = await self.execute(query)
        return [self._map_to_domain(r) for r in result.scalars().all()]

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
    ) -> Revision:
        orm_rev = OrmRevision(
            for_date=for_date,
            weekday=for_date.weekday(),
            header=header,
            content_hash=content_hash,
            group_hashes={str(g): h for g, h in group_hashes.items()},
            base_audiences={str(g): a for g, a in snapshot.base_audiences.items()},
            kind=kind.value,
            changed_groups=changed_groups,
            diff=_serialize_diff(diff),
            parent_revision_id=parent_revision_id,
            status=status.value,
        )
        self.session.add(orm_rev)
        await self.flush()

        entries = snapshot.lessons
        self._insert_entries(orm_rev.id, entries)
        await self.flush()

        return self._map_to_domain(orm_rev)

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
    ) -> Revision | None:
        stmt = (
            update(OrmRevision)
            .where(OrmRevision.id == revision_id)
            .values(
                header=header,
                content_hash=content_hash,
                group_hashes={str(g): h for g, h in group_hashes.items()},
                base_audiences={str(g): a for g, a in snapshot.base_audiences.items()},
                kind=kind.value,
                changed_groups=changed_groups,
                diff=_serialize_diff(diff),
                parent_revision_id=parent_revision_id,
                status=RevisionStatus.SETTLING.value,
                stable_polls=0,
                settled_at=None,
                anomaly_reported_at=None,
            )
            .returning(OrmRevision)
        )
        result = await self.execute(stmt)
        orm_rev = result.scalar_one_or_none()

        if not orm_rev:
            return None

        await self.execute(
            delete(OrmEntry).where(OrmEntry.revision_id == revision_id)
        )
        entries = snapshot.lessons
        self._insert_entries(revision_id, entries)
        await self.flush()

        return self._map_to_domain(orm_rev)

    async def bump_stable(self, revision_id: int) -> Revision | None:
        stmt = (
            update(OrmRevision)
            .where(OrmRevision.id == revision_id)
            .values(stable_polls=OrmRevision.stable_polls + 1)
            .returning(OrmRevision)
        )
        result = await self.execute(stmt)
        orm_rev = result.scalar_one_or_none()

        if not orm_rev:
            return None

        return self._map_to_domain(orm_rev)

    async def mark_settled(self, revision_id: int, settled_at: datetime) -> Revision | None:
        return await self._update_fields(revision_id, settled_at=settled_at)

    async def mark_anomaly_review(self, revision_id: int) -> Revision | None:
        return await self._update_fields(revision_id, status=RevisionStatus.ANOMALY_REVIEW)

    async def mark_anomaly_reported(
        self, revision_id: int, reported_at: datetime
    ) -> Revision | None:
        return await self._update_fields(revision_id, anomaly_reported_at=reported_at)

    async def mark_pending_approval(self, revision_id: int) -> Revision | None:
        return await self._update_fields(revision_id, status=RevisionStatus.PENDING_APPROVAL)

    async def mark_approved(self, revision_id: int) -> Revision | None:
        return await self._update_fields(revision_id, status=RevisionStatus.APPROVED)

    async def mark_rejected(self, revision_id: int) -> Revision | None:
        return await self._update_fields(revision_id, status=RevisionStatus.REJECTED)

    async def mark_published(self, revision_id: int, published_at: datetime) -> Revision | None:
        return await self._update_fields(
            revision_id, status=RevisionStatus.PUBLISHED, published_at=published_at
        )

    async def _update_fields(
        self,
        revision_id: int,
        *,
        status: RevisionStatus | None = None,
        settled_at: datetime | None = None,
        published_at: datetime | None = None,
        anomaly_reported_at: datetime | None = None,
    ) -> Revision | None:
        db_values: dict[str, object] = {}
        if status is not None:
            db_values["status"] = status.value
        if settled_at is not None:
            db_values["settled_at"] = settled_at
        if published_at is not None:
            db_values["published_at"] = published_at
        if anomaly_reported_at is not None:
            db_values["anomaly_reported_at"] = anomaly_reported_at
        stmt = (
            update(OrmRevision)
            .where(OrmRevision.id == revision_id)
            .values(**db_values)
            .returning(OrmRevision)
        )
        result = await self.execute(stmt)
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
        result = await self.execute(query)
        return [
            ResolvedLesson(
                group_id=e.study_group_id,
                date=rev.for_date,
                position=e.position,
                subgroup=e.subgroup,
                ordinal=e.ordinal or 0,
                slot=e.slot,
                half=LessonHalf(e.half or LessonHalf.FULL.value),
                start=e.start_sec,
                end=e.end_sec,
                kind=LessonKind(e.kind or LessonKind.LESSON.value),
                subject=e.subject,
                teacher=e.teacher,
                audience=e.audience,
                flags=frozenset(LessonFlag(flag) for flag in (e.flags or [])),
                source_time=e.starts_at,
            )
            for e in result.scalars().all()
        ]

    async def latest_group_ids(self) -> list[int]:
        latest_id = await self.scalar(
            select(OrmRevision.id)
            .where(OrmRevision.status != RevisionStatus.REJECTED.value)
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
        result = await self.execute(query)
        return list(result.scalars().all())

    async def remove(self, revision_id: int) -> bool:
        stmt = delete(OrmRevision).where(OrmRevision.id == revision_id)
        result = await self.execute(stmt)
        return self.cursor_rowcount(result) > 0

    def _insert_entries(self, revision_id: int, entries: list[TimetableEntry] | list[ResolvedLesson]) -> None:
        for entry in entries:
            if isinstance(entry, ResolvedLesson):
                fields = {
                    "starts_at": entry.source_time, "ordinal": entry.ordinal,
                    "slot": entry.slot, "half": entry.half.value,
                    "start_sec": entry.start, "end_sec": entry.end,
                    "kind": entry.kind.value, "flags": sorted(flag.value for flag in entry.flags),
                }
            else:
                fields = {
                    "starts_at": entry.starts_at, "ordinal": None,
                    "slot": None, "half": None, "start_sec": None,
                    "end_sec": None, "kind": None, "flags": list[str](),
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

    def _map_to_domain(self, orm_rev: OrmRevision) -> Revision:
        return Revision(
            id=orm_rev.id,
            for_date=orm_rev.for_date,
            weekday=orm_rev.weekday,
            header=orm_rev.header,
            content_hash=orm_rev.content_hash,
            group_hashes={int(g): h for g, h in (orm_rev.group_hashes or {}).items()},
            base_audiences={int(g): a for g, a in (orm_rev.base_audiences or {}).items()},
            kind=RevisionKind(orm_rev.kind),
            changed_groups=[int(g) for g in (orm_rev.changed_groups or [])],
            diff=_deserialize_diff(orm_rev.diff or {}),
            parent_revision_id=orm_rev.parent_revision_id,
            status=RevisionStatus(orm_rev.status),
            stable_polls=orm_rev.stable_polls,
            detected_at=orm_rev.detected_at,
            settled_at=orm_rev.settled_at,
            published_at=orm_rev.published_at,
            anomaly_reported_at=orm_rev.anomaly_reported_at,
        )
