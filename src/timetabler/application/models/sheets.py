from dataclasses import dataclass


@dataclass
class SheetSource:
    weekday: int
    spreadsheet_id: str | None
    last_header: str | None
    last_hash: str | None


@dataclass
class SheetsSettings:
    schedule_range: str
    date_cell: str
    poll_interval_seconds: int
    lookahead_poll_seconds: int
    require_confirmation: bool
    anomaly_review_seconds: int = 600


@dataclass
class SpreadsheetProbe:
    error: str | None
    service_account_email: str | None

    @property
    def ok(self) -> bool:
        return self.error is None
