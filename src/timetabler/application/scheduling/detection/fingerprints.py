import hashlib
from collections.abc import Sequence

import orjson

from timetabler.application.ports.schedule_parser import CellValue
from timetabler.domain.schedule import ResolvedLesson, ResolvedTimetable, TimetableEntry


def group_hash(entries: Sequence[TimetableEntry | ResolvedLesson]) -> str:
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
    return hashlib.sha256(orjson.dumps(rows)).hexdigest()


def group_hashes(snapshot: ResolvedTimetable) -> dict[int, str]:
    by_group: dict[int, list[TimetableEntry]] = {}
    for entry in snapshot.source_entries:
        by_group.setdefault(entry.group_id, []).append(entry)
    return {
        group_id: group_hash(entries)
        for group_id, entries in by_group.items()
    }
