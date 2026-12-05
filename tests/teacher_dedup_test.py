from datetime import date

import pytest

from timetabler.application.scheduling.detection.validation import (
    dedupe_teacher_names,
    normalize_teacher_format,
)
from timetabler.domain.schedule import TimetableEntry

D = date(2026, 12, 5)


def _entry(teacher: str | None, position: int = 1) -> TimetableEntry:
    return TimetableEntry(
        group_id=1125, date=D, position=position, subject="Математика", teacher=teacher,
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Бобрик А.Г.", "Бобрик А.Г."),
        ("Томило ЮИ.", "Томило Ю.И."),
        ("Томило ЮИ", "Томило Ю.И."),
        ("Шавейко А. В.", "Шавейко А.В."),
        ("Шавейко А.В.", "Шавейко А.В."),
        ("Томило Ю.И.", "Томило Ю.И."),
        ("Винник Р.А.", "Винник Р.А."),
        ("Иванов", "Иванов"),
        ("🏃 Физкультура", "🏃 Физкультура"),
        ("нет", "нет"),
    ],
)
def test_normalize_teacher_format(raw: str, expected: str) -> None:
    assert normalize_teacher_format(raw) == expected


def test_dedupe_prefers_directory_variant() -> None:
    entries = [
        _entry("Коваленко Н.М.", position=1),
        _entry("Коваленко Н.В.", position=2),
    ]
    result = dedupe_teacher_names(entries, ["Коваленко Н.В."])
    assert [e.teacher for e in result] == ["Коваленко Н.В.", "Коваленко Н.В."]


def test_dedupe_without_directory_prefers_frequency() -> None:
    entries = [
        _entry("Мостовская Т.Е.", position=1),
        _entry("Мостовская О.С.", position=2),
        _entry("Мостовская О.С.", position=3),
    ]
    result = dedupe_teacher_names(entries, [])
    assert [e.teacher for e in result] == ["Мостовская О.С."] * 3


def test_dedupe_tiebreak_alphabetical() -> None:
    entries = [
        _entry("Коваленко Н.М.", position=1),
        _entry("Коваленко Н.В.", position=2),
    ]
    result = dedupe_teacher_names(entries, [])
    assert len({e.teacher for e in result}) == 1
    assert result[0].teacher == result[1].teacher


def test_trus_exception_both_kept() -> None:
    entries = [
        _entry("Трус Е.А.", position=1),
        _entry("Трус Н.Н.", position=2),
    ]
    result = dedupe_teacher_names(entries, [])
    assert [e.teacher for e in result] == ["Трус Е.А.", "Трус Н.Н."]


def test_dedupe_skips_absent_values_and_none() -> None:
    entries = [
        _entry("нет", position=1),
        _entry(None, position=2),
        _entry("Бобрик А.Г.", position=3),
    ]
    result = dedupe_teacher_names(entries, [], absent_values=("нет",))
    assert [e.teacher for e in result] == ["нет", None, "Бобрик А.Г."]


def test_dedupe_no_conflict_returns_same_entries() -> None:
    entries = [_entry("Бобрик А.Г."), _entry("Винник Р.А.", position=2)]
    result = dedupe_teacher_names(entries, [])
    assert result == entries


def test_dedupe_case_insensitive_surname() -> None:
    entries = [
        _entry("Коваленко Н.В.", position=1),
        _entry("коваленко Н.В.", position=2),
    ]
    result = dedupe_teacher_names(entries, ["Коваленко Н.В."])
    assert result[1].teacher == "Коваленко Н.В."
