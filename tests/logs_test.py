from timetabler.application.administration.logs import (
    LogFilter,
    LogsService,
    parse_entries,
)

SAMPLE = """2026-12-05T14:30:00+0300 INFO [events|service:12] 🚀 Timetabler запускается
2026-12-05T14:30:05+0300 WARNING [timetabler.poller|poller:40] Sheets timeout, retrying
2026-12-05T14:30:06+0300 ERROR [timetabler.dao|base:17] write failed
Traceback (most recent call last):
  File "x.py", line 1, in <module>
    boom
sqlalchemy.exc.InterfaceError: connection closed
2026-12-05T14:31:00+0300 INFO [events|publish:90] 📤 Ревизия #78 опубликована
"""


def test_parse_multiline_traceback_joined() -> None:
    entries = parse_entries(SAMPLE)
    assert len(entries) == 4
    error = entries[2]
    assert error.level == "ERROR"
    assert "Traceback" in error.text
    assert "connection closed" in error.text
    assert error.first_line == "write failed"


def test_entries_newest_first_and_filter(tmp_path) -> None:
    log = tmp_path / "logs.log"
    log.write_text(SAMPLE, encoding="utf-8")
    service = LogsService(log)

    all_entries = service.entries(LogFilter.ALL)
    assert len(all_entries) == 4
    assert all_entries[0].first_line.startswith("📤")
    assert all_entries[-1].first_line.startswith("🚀")

    events = service.entries(LogFilter.EVENTS)
    assert len(events) == 2
    assert all(e.logger == "events" for e in events)

    errors = service.entries(LogFilter.ERRORS)
    assert len(errors) == 2
    assert {e.level for e in errors} == {"WARNING", "ERROR"}


def test_missing_file_returns_empty(tmp_path) -> None:
    service = LogsService(tmp_path / "nope.log")
    assert service.entries(LogFilter.ALL) == []


def test_garbage_lines_before_first_entry_ignored() -> None:
    entries = parse_entries("random noise\n" + SAMPLE)
    assert len(entries) == 4
    assert entries[0].first_line.startswith("🚀")
