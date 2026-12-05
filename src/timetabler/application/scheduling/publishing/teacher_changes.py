from collections.abc import Hashable

from timetabler.application.ports.repositories import RevisionReadRepository
from timetabler.application.scheduling.browse import lesson_teacher, lessons_for_teacher
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.domain.revisions import Revision, RevisionKind
from timetabler.domain.schedule import DaySchedule


def teacher_keys(day: DaySchedule, teacher: str) -> frozenset[tuple[Hashable, ...]]:
    return frozenset(
        (
            lesson.group_id,
            lesson.position,
            lesson.subgroup,
            lesson.subject,
            lesson.audience,
            lesson.start,
            lesson.end,
        )
        for lesson in lessons_for_teacher(day, teacher)
    )


def canonical_teacher_names(day: DaySchedule) -> set[str]:
    return {
        teacher
        for lessons in day.by_group.values()
        for lesson in lessons
        if (teacher := lesson_teacher(lesson))
    }


class TeacherChangeDetector:
    def __init__(
        self,
        revisions_dao: RevisionReadRepository,
        schedule_catalog: ScheduleCatalog,
    ) -> None:
        self.revisions_dao = revisions_dao
        self.schedule_catalog = schedule_catalog

    async def changed_teachers(self, revision: Revision, day: DaySchedule) -> set[str]:
        teachers = canonical_teacher_names(day)
        if not teachers:
            return set()
        if revision.kind == RevisionKind.NEW or revision.parent_revision_id is None:
            return set(teachers)
        parent = await self.revisions_dao.get_by_id(revision.parent_revision_id)
        if parent is None or parent.for_date != revision.for_date:
            return set(teachers)
        old_day = await self.schedule_catalog.revision_schedule(parent)
        old_teachers = canonical_teacher_names(old_day)
        return {
            teacher
            for teacher in teachers | old_teachers
            if teacher_keys(day, teacher) != teacher_keys(old_day, teacher)
        }
