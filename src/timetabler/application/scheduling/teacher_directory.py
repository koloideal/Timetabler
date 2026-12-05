from collections.abc import Iterable
from dataclasses import replace

from timetabler.application.config import GridParserConfig
from timetabler.application.ports.repositories import KnownTeacherRepository
from timetabler.application.scheduling.browse import merged_teacher_index, pe_teacher_name
from timetabler.application.scheduling.detection.validation import (
    dedupe_teacher_names,
    normalize_teacher_format,
)
from timetabler.domain.schedule import ResolvedTimetable, TimetableEntry


class TeacherDirectory:
    def __init__(self, teachers: KnownTeacherRepository, config: GridParserConfig) -> None:
        self.teachers = teachers
        self.config = config

    async def merged_index(self, schedule_names: Iterable[str]) -> list[str]:
        directory = await self.teachers.list_names()
        merged = merged_teacher_index(
            schedule_names, directory, self.config.absent_teacher_values
        )
        return [
            pe_teacher_name(),
            *(name for name in merged if name != pe_teacher_name()),
        ]

    async def dedupe_entries(self, entries: list[TimetableEntry]) -> list[TimetableEntry]:
        normalized = [
            replace(entry, teacher=normalize_teacher_format(entry.teacher))
            if entry.teacher
            else entry
            for entry in entries
        ]
        return dedupe_teacher_names(
            normalized,
            await self.teachers.list_names(),
            self.config.absent_teacher_values,
        )

    async def record_snapshot(self, snapshot: ResolvedTimetable) -> None:
        await self.teachers.touch(
            entry.teacher for entry in snapshot.lessons if entry.teacher is not None
        )
