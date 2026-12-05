from datetime import date, datetime

from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    RevisionWriteRepository,
    StudyGroupRepository,
)
from timetabler.domain.revisions import DiffLine, Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import ResolvedLesson, ResolvedTimetable


class RevisionService:
    def __init__(
        self,
        revisions_read: RevisionReadRepository,
        revisions_write: RevisionWriteRepository,
        study_groups_dao: StudyGroupRepository,
    ) -> None:
        self.revisions_read = revisions_read
        self.revisions_write = revisions_write
        self.study_groups_dao = study_groups_dao

    async def get_by_id(self, revision_id: int) -> Revision | None:
        return await self.revisions_read.get_by_id(revision_id)

    async def get_published(self, for_date: date) -> Revision | None:
        return await self.revisions_read.get_published(for_date)

    async def get_latest_published(self) -> Revision | None:
        return await self.revisions_read.get_latest_published()

    async def get_hidden_dates(self, since: date) -> list[date]:
        return await self.revisions_read.get_hidden_dates(since)

    async def hide_day(self, for_date: date) -> list[Revision]:
        for status in (RevisionStatus.SETTLING, RevisionStatus.PENDING_APPROVAL):
            for revision in await self.revisions_read.get_by_status(status):
                if revision.for_date == for_date:
                    await self.revisions_write.remove(revision.id)
        return await self.revisions_write.hide_published(for_date)

    async def get_settling(self, for_date: date) -> Revision | None:
        return await self.revisions_read.get_settling(for_date)

    async def get_by_status(self, status: RevisionStatus) -> list[Revision]:
        return await self.revisions_read.get_by_status(status)

    async def get_entries(self, revision_id: int) -> list[ResolvedLesson]:
        return await self.revisions_read.get_entries(revision_id)

    async def latest_group_ids(self) -> list[int]:
        return await self.revisions_read.latest_group_ids()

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

    async def mark_settled(self, revision_id: int, settled_at: datetime) -> Revision | None:
        return await self.revisions_write.mark_settled(revision_id, settled_at)

    async def mark_pending_approval(self, revision_id: int) -> Revision | None:
        return await self.revisions_write.mark_pending_approval(revision_id)

    async def mark_approved(self, revision_id: int) -> Revision | None:
        return await self.revisions_write.mark_approved(revision_id)

    async def mark_rejected(self, revision_id: int) -> Revision | None:
        return await self.revisions_write.mark_rejected(revision_id)

    async def mark_published(self, revision_id: int, published_at: datetime) -> Revision | None:
        return await self.revisions_write.mark_published(revision_id, published_at)

    async def delete(self, revision_id: int) -> bool:
        return await self.revisions_write.remove(revision_id)

    async def _ensure_study_groups(self, snapshot: ResolvedTimetable) -> None:
        known = {g.group_id for g in await self.study_groups_dao.get_all()}
        for group_id in sorted(
            {e.group_id for e in snapshot.source_entries if e.group_id not in known}
        ):
            await self.study_groups_dao.create(group_id, None)
