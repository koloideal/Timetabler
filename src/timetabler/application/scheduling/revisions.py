from dataclasses import dataclass
from datetime import date

from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    RevisionWriteRepository,
    StudyGroupRepository,
)
from timetabler.domain.revisions import DiffLine, Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import ResolvedTimetable


@dataclass(frozen=True)
class DayRevisionOverview:
    published: Revision | None
    settling: Revision | None
    pending: Revision | None


class RevisionCatalog:
    def __init__(self, revisions_read: RevisionReadRepository) -> None:
        self.revisions_read = revisions_read

    async def day_overview(self, for_date: date) -> DayRevisionOverview:
        pending = next(
            (
                r
                for r in await self.revisions_read.get_by_status(RevisionStatus.PENDING_APPROVAL)
                if r.for_date == for_date
            ),
            None,
        )
        return DayRevisionOverview(
            published=await self.revisions_read.get_published(for_date),
            settling=(
                await self.revisions_read.get_settling(for_date)
                or await self.revisions_read.get_anomaly_review(for_date)
            ),
            pending=pending,
        )

    async def pending_for_date(self, for_date: date) -> Revision | None:
        return next(
            (
                r
                for r in await self.revisions_read.get_by_status(RevisionStatus.PENDING_APPROVAL)
                if r.for_date == for_date
            ),
            None,
        )


class RevisionWriteService:
    def __init__(
        self,
        revisions_read: RevisionReadRepository,
        revisions_write: RevisionWriteRepository,
        study_groups_dao: StudyGroupRepository,
    ) -> None:
        self.revisions_read = revisions_read
        self.revisions_write = revisions_write
        self.study_groups_dao = study_groups_dao

    async def hide_day(self, for_date: date) -> list[Revision]:
        for status in (
            RevisionStatus.SETTLING,
            RevisionStatus.ANOMALY_REVIEW,
            RevisionStatus.PENDING_APPROVAL,
        ):
            for revision in await self.revisions_read.get_by_status(status):
                if revision.for_date == for_date:
                    await self.revisions_write.remove(revision.id)
        return await self.revisions_write.hide_published(for_date)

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
        snapshot: ResolvedTimetable,
    ) -> Revision:
        await self._ensure_study_groups(snapshot)
        return await self.revisions_write.create(
            for_date=for_date,
            header=header,
            content_hash=content_hash,
            group_hashes=group_hashes,
            kind=kind,
            changed_groups=changed_groups,
            diff=diff,
            parent_revision_id=parent_revision_id,
            status=RevisionStatus.SETTLING,
            snapshot=snapshot,
        )

    async def refresh_candidate(
        self,
        revision: Revision,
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
        await self._ensure_study_groups(snapshot)
        return await self.revisions_write.replace_snapshot(
            revision.id,
            header=header,
            content_hash=content_hash,
            group_hashes=group_hashes,
            kind=kind,
            changed_groups=changed_groups,
            diff=diff,
            parent_revision_id=parent_revision_id,
            snapshot=snapshot,
        )

    async def bump_stable(self, revision_id: int) -> Revision | None:
        return await self.revisions_write.bump_stable(revision_id)

    async def delete(self, revision_id: int) -> bool:
        return await self.revisions_write.remove(revision_id)

    async def _ensure_study_groups(self, snapshot: ResolvedTimetable) -> None:
        known = {g.group_id for g in await self.study_groups_dao.get_all()}
        for group_id in sorted(
            {e.group_id for e in snapshot.source_entries if e.group_id not in known}
        ):
            await self.study_groups_dao.create(group_id, None)
