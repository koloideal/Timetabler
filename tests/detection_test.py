from datetime import date

from timetabler.application.scheduling.detection.snapshots import parse_header_date

FORMATS = ("%d.%m.%Y", "%Y-%m-%d")


def test_parse_header_date_typical() -> None:
    assert parse_header_date(
        "РАСПИСАНИЕ ЗАНЯТИЙ НА 05.11.2026", FORMATS
    ) == date(2026, 11, 5)


def test_parse_header_date_iso() -> None:
    assert parse_header_date("на 2026-11-05", FORMATS) == date(2026, 11, 5)


def test_parse_header_date_no_date() -> None:
    assert parse_header_date("РАСПИСАНИЕ ЗАНЯТИЙ", FORMATS) is None
    assert parse_header_date("", FORMATS) is None


def test_parse_header_date_short_year_not_matched() -> None:
    assert parse_header_date("на 05.11.26", FORMATS) is None


def test_parse_header_date_spaces_inside() -> None:
    assert parse_header_date(
        "РАСПИСАНИЕ ЗАНЯТИЙ НА 10 .11.2026", FORMATS
    ) == date(2026, 11, 10)
    assert parse_header_date("на 2026- 11 - 05", FORMATS) == date(2026, 11, 5)
