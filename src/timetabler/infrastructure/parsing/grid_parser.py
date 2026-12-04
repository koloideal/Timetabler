import logging
import re
from datetime import date, datetime, time

from timetabler.application.exceptions import TimetableParseError
from timetabler.application.ports.schedule_parser import CellValue, ScheduleParser
from timetabler.domain.schedule import ParsedTimetable, TimetableEntry
from timetabler.infrastructure.config.app import AppConfig


class GridScheduleParser(ScheduleParser):
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._group_re = re.compile(config.grid.group_pattern)
        self._boundary_re = re.compile(config.grid.boundary_pattern, re.IGNORECASE)
        self._latin_re = re.compile(config.grid.subject_latin_pattern)
        self._cyrillic_re = re.compile(config.grid.subject_cyrillic_pattern)
        self._logger = logging.getLogger(__name__)

    def parse(self, values: list[list[CellValue]], default_date: date) -> ParsedTimetable:
        parsed = ParsedTimetable()
        group_id: int | None = None
        seen_group = False
        empty_streak = 0
        grid = self.config.grid

        for row_no, raw_row in enumerate(values, start=1):
            row = list(raw_row[:grid.main_columns])
            row += [None] * (grid.main_columns - len(row))

            if all(self._text(c) is None for c in row):
                empty_streak += 1
                if empty_streak >= grid.gap_reset_rows:
                    group_id = None
                continue
            empty_streak = 0

            label = self._text(row[grid.group_col])
            if label is not None:
                if self._boundary_re.match(label):
                    if seen_group:
                        self._logger.debug(
                            "Grid truncated at row %s: repeated document header %r",
                            row_no, label,
                        )
                        break
                    group_id = None
                    continue
                match = self._group_re.match(label)
                if match:
                    group_id = int(re.sub(r"\s+", "", match.group(1)))
                    seen_group = True
                    base_audience = self._text(match.group(2))
                    if base_audience:
                        parsed.base_audiences.setdefault(group_id, base_audience)
                else:
                    group_id = None

            subject = self._text(row[grid.subject_col])
            if (
                subject is not None
                and seen_group
                and self._latin_re.search(subject) is not None
                and self._cyrillic_re.search(subject) is None
            ):
                self._logger.debug(
                    "Grid truncated at row %s: latin-only subject %r — "
                    "schedule content is over",
                    row_no, subject,
                )
                break
            if group_id is None or subject is None:
                continue

            entries = self._entries(row, row_no, group_id, subject, default_date)
            parsed.entries.extend(entries)

        return parsed

    def _text(self, raw: CellValue) -> str | None:
        if raw is None:
            return None
        if isinstance(raw, float) and raw.is_integer():
            raw = int(raw)
        text = str(raw).strip()
        return text if text not in self.config.grid.skipped_cell_values else None

    def _absent(self, teacher: str | None) -> bool:
        return (
            teacher is not None
            and teacher.casefold().rstrip(".") in self.config.grid.absent_teacher_values
        )

    def _position(self, raw: CellValue, row_no: int) -> int | None:
        text = self._text(raw)
        if text is None:
            return None
        try:
            return int(float(text))
        except ValueError:
            raise TimetableParseError(f"Строка {row_no}: номер пары «{text}» не число")

    def _starts_at(self, raw: CellValue, row_no: int) -> time | None:
        if isinstance(raw, datetime):
            return raw.time()
        if isinstance(raw, time):
            return raw
        text = self._text(raw)
        if text is None:
            return None
        moved = re.search(r"[сc]\s*(\d{1,2}\s*:\s*\d{2})", text)
        candidates = re.findall(r"\d{1,2}\s*:\s*\d{2}", text)
        for candidate in ([moved.group(1)] if moved else []) + candidates:
            candidate = re.sub(r"\s+", "", candidate)
            try:
                return datetime.strptime(candidate, self.config.time_format).time()
            except ValueError:
                continue
        raise TimetableParseError(f"Строка {row_no}: непонятное время «{text}»")

    def _entries(
        self,
        row: list[CellValue],
        row_no: int,
        group_id: int,
        subject: str,
        default_date: date,
    ) -> list[TimetableEntry]:
        grid = self.config.grid
        position = self._position(row[grid.position_col], row_no)
        sets: list[tuple[int | None, time | None, str | None, str | None]] = [
            (
                subgroup,
                self._starts_at(row[time_col], row_no),
                self._text(row[teacher_col]),
                self._text(row[audience_col]),
            )
            for subgroup, time_col, teacher_col, audience_col in grid.subgroup_sets
        ]

        s1, s2 = sets
        s1_absent, s2_absent = self._absent(s1[2]), self._absent(s2[2])
        s1_lesson = not s1_absent and (s1[1] is not None or s1[2] is not None)
        s2_lesson = not s2_absent and (s2[1] is not None or s2[2] is not None)
        if s1_lesson and s2_lesson:
            pass
        elif s2_lesson:
            sets = [(s2[0], s2[1], s2[2], s2[3] or (None if s1_absent else s1[3]))]
        elif s1_absent:
            return []
        elif s2_absent:
            sets = [s1]
        else:
            sets = [(None, s1[1], s1[2], s1[3] or s2[3])]

        return [
            TimetableEntry(
                group_id=group_id,
                date=default_date,
                position=position,
                subject=subject,
                teacher=teacher,
                audience=audience,
                starts_at=starts_at,
                subgroup=subgroup,
            )
            for subgroup, starts_at, teacher, audience in sets
        ]
