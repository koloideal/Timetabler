from datetime import date, datetime, time
from typing import Protocol

from timetabler.domain.schedule import ParsedTimetable

type CellValue = str | int | float | bool | datetime | time | None


class ScheduleParser(Protocol):
    def parse(
        self, values: list[list[CellValue]], default_date: date
    ) -> ParsedTimetable: ...
