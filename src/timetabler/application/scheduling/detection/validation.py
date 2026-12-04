from timetabler.domain.schedule import LessonFlag, ResolvedLesson, ResolvedTimetable, TimetableEntry


def conflict_groups(snapshot: ResolvedTimetable) -> list[int]:
    return sorted(
        {
            lesson.group_id
            for lesson in snapshot.lessons
            if LessonFlag.CONFLICT in lesson.flags
        }
    )


def only_curator_hours(
    entries: list[TimetableEntry], kur_markers: tuple[str, ...] | list[str]
) -> bool:
    return bool(entries) and all(
        any(marker in entry.subject.lower() for marker in kur_markers)
        for entry in entries
    )


def snapshot_is_sane(
    snapshot: ResolvedTimetable, parent_entries: list[ResolvedLesson]
) -> bool:
    if not snapshot.source_entries:
        return False
    if not parent_entries:
        return True
    old_groups = {entry.group_id for entry in parent_entries}
    new_groups = {entry.group_id for entry in snapshot.source_entries}
    return len(new_groups) >= len(old_groups) * 2 / 3
