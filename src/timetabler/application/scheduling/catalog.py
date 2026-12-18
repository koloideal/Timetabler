from dataclasses import replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    StudyGroupRepository,
)
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import DaySchedule, ParsedTimetable, ResolvedLesson, TimetableEntry
from timetabler.domain.timing import LessonTimingResolver


class ScheduleCatalog:
    def __init__(
        self,
        revisions_dao: RevisionReadRepository,
        study_groups_dao: StudyGroupRepository,
        timing: LessonTimingResolver,
        update_timezone: ZoneInfo,
        creator_id: int,
    ) -> None:
        self.revisions_dao = revisions_dao
        self.study_groups_dao = study_groups_dao
        self.timing = timing
        self.update_timezone = update_timezone
        self.creator_id = creator_id

    async def build_day(
        self,
        entries: list[ResolvedLesson],
        base_audiences: dict[int, str],
        updated_at: datetime | None = None,
    ) -> DaySchedule:
        aliases = {
            group.group_id: group.alias for group in await self.study_groups_dao.get_all()
        }
        by_group: dict[int, list[ResolvedLesson]] = {}
        for entry in entries:
            by_group.setdefault(entry.group_id, []).append(entry)

        group_aliases = {}
        split: set[int] = set()
        for group_id, group_entries in by_group.items():
            group_aliases[group_id] = aliases.get(group_id)
            if any(entry.subgroup is not None for entry in group_entries):
                split.add(group_id)

        return DaySchedule(
            by_group=by_group,
            audiences=base_audiences,
            group_aliases=group_aliases,
            split=split,
            updated_at=updated_at,
        )

    async def day_schedule(
        self, for_date: date, viewer_id: int | None = None
    ) -> DaySchedule:
        revision = await self.revisions_dao.get_published(for_date)
        if revision is None and viewer_id == self.creator_id:
            revision = await self.revisions_dao.get_hidden(for_date)
        if revision is None:
            return await self.build_day([], {})
        day = await self.revision_schedule(revision)
        if revision.status == RevisionStatus.HIDDEN:
            return replace(day, hidden=True)
        return day

    async def revision_schedule(self, revision: Revision) -> DaySchedule:
        entries = await self.revisions_dao.get_entries(revision.id)
        if entries and all(lesson.ordinal == 0 for lesson in entries):
            parsed = ParsedTimetable(
                entries=[
                    TimetableEntry(
                        group_id=lesson.group_id,
                        date=revision.for_date,
                        position=lesson.position,
                        subject=lesson.subject,
                        teacher=lesson.teacher,
                        audience=lesson.audience,
                        starts_at=lesson.source_time,
                        subgroup=lesson.subgroup,
                    )
                    for lesson in entries
                ]
            )
            entries = self.timing.resolve(parsed, revision.for_date)
        day = await self.build_day(
            entries,
            revision.base_audiences,
            updated_at=revision.published_at or datetime.now(self.update_timezone),
        )
        if revision.kind == RevisionKind.EDIT:
            return replace(day, updated_groups=frozenset(revision.changed_groups))
        return day
