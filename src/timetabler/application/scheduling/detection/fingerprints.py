from collections.abc import Sequence

from timetabler.application.ports.content_hasher import ContentHasher
from timetabler.application.ports.schedule_parser import CellValue
from timetabler.domain.schedule import ResolvedLesson, ResolvedTimetable, TimetableEntry


def group_hash(
    entries: Sequence[TimetableEntry | ResolvedLesson], hasher: ContentHasher
) -> str:
    def columns(entry: TimetableEntry | ResolvedLesson) -> list[CellValue]:
        if isinstance(entry, ResolvedLesson):
            return [
                entry.ordinal,
                entry.position,
                entry.subgroup,
                entry.slot,
                entry.half,
                entry.start,
                entry.end,
                entry.subject,
                entry.teacher,
                entry.audience,
            ]
        return [
            None,
            entry.position,
            entry.subgroup,
            None,
            None,
            None,
            None,
            entry.subject,
            entry.teacher,
            entry.audience,
        ]

    rows = [
        columns(entry)
        for entry in sorted(
            entries,
            key=lambda entry: (
                entry.position is None,
                entry.position or 0,
                entry.subgroup or 0,
            ),
        )
    ]
    return hasher.digest(rows)


def group_hashes(snapshot: ResolvedTimetable, hasher: ContentHasher) -> dict[int, str]:
    by_group: dict[int, list[TimetableEntry]] = {}
    for entry in snapshot.source_entries:
        by_group.setdefault(entry.group_id, []).append(entry)
    return {
        group_id: group_hash(entries, hasher)
        for group_id, entries in by_group.items()
    }
