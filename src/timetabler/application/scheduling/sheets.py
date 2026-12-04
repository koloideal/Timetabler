import logging
from datetime import date

from timetabler.application.models import SheetSource
from timetabler.application.ports.repositories import SheetSourceRepository
from timetabler.application.ports.sheet_reader import SheetWorkbookExporter


class SheetsService:
    def __init__(self, sheet_sources_dao: SheetSourceRepository, workbook_exporter: SheetWorkbookExporter) -> None:
        self.sheet_sources_dao = sheet_sources_dao
        self.workbook_exporter = workbook_exporter
        self._events = logging.getLogger("events")

    async def list_sources(self) -> list[SheetSource]:
        return await self.sheet_sources_dao.get_all()

    async def get_source(self, weekday: int) -> SheetSource | None:
        return await self.sheet_sources_dao.get_by_weekday(weekday)

    async def set_spreadsheet(self, weekday: int, spreadsheet_id: str | None) -> None:
        await self.sheet_sources_dao.set_spreadsheet(weekday, spreadsheet_id)
        state = "привязана" if spreadsheet_id else "отвязана"
        self._events.info("📊 Таблица для weekday=%s %s", weekday, state)

    async def mark_header(self, weekday: int, last_header: str) -> None:
        await self.sheet_sources_dao.set_last_header(weekday, last_header)

    async def set_last_hash(self, weekday: int, last_hash: str) -> None:
        await self.sheet_sources_dao.set_last_hash(weekday, last_hash)

    async def export_xlsx(self, for_date: date) -> bytes | None:
        source = await self.get_source(for_date.weekday())
        if not source or not source.spreadsheet_id:
            return None
        return await self.workbook_exporter.export_xlsx(source.spreadsheet_id)
