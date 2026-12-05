import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

_LINE_START = re.compile(
    r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{4})"
    r"\s+(DEBUG|INFO|WARNING|ERROR|CRITICAL)"
    r"\s+\[([^|\]]+)\|[^]]*\]"
    r"\s?(.*)$"
)


class LogFilter(StrEnum):
    ALL = "all"
    EVENTS = "events"
    ERRORS = "errors"


@dataclass(frozen=True)
class LogEntry:
    timestamp: str
    level: str
    logger: str
    text: str

    @property
    def first_line(self) -> str:
        return self.text.splitlines()[0] if self.text else ""


def parse_entries(text: str) -> list[LogEntry]:
    entries: list[LogEntry] = []
    for line in text.splitlines():
        match = _LINE_START.match(line)
        if match:
            entries.append(
                LogEntry(
                    timestamp=match.group(1),
                    level=match.group(2),
                    logger=match.group(3),
                    text=match.group(4),
                )
            )
        elif entries:
            previous = entries[-1]
            entries[-1] = LogEntry(
                timestamp=previous.timestamp,
                level=previous.level,
                logger=previous.logger,
                text=f"{previous.text}\n{line}",
            )
    return entries


def _matches(entry: LogEntry, flt: LogFilter) -> bool:
    if flt == LogFilter.EVENTS:
        return entry.logger == "events"
    if flt == LogFilter.ERRORS:
        return entry.level in ("WARNING", "ERROR", "CRITICAL")
    return True


class LogsService:
    def __init__(self, file_path: Path, limit: int = 500) -> None:
        self.file_path = file_path
        self.limit = limit

    def entries(self, flt: LogFilter) -> list[LogEntry]:
        try:
            text = self.file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        parsed = parse_entries(text)
        matched = (entry for entry in reversed(parsed) if _matches(entry, flt))
        result: list[LogEntry] = []
        for entry in matched:
            if len(result) >= self.limit:
                break
            result.append(entry)
        return result
