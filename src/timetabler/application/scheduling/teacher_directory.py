from collections.abc import Iterable

from timetabler.application.config import AppConfig
from timetabler.application.ports.repositories import KnownTeacherRepository
from timetabler.application.scheduling.browse import merged_teacher_index, pe_teacher_name


class TeacherDirectory:
    def __init__(self, teachers: KnownTeacherRepository, app_config: AppConfig) -> None:
        self.teachers = teachers
        self.app_config = app_config

    async def merged_index(self, schedule_names: Iterable[str]) -> list[str]:
        directory = await self.teachers.list_names()
        merged = merged_teacher_index(
            schedule_names, directory, self.app_config.grid.absent_teacher_values
        )
        return [
            pe_teacher_name(),
            *(name for name in merged if name != pe_teacher_name()),
        ]
