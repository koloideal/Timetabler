import logging
from datetime import date

from timetabler.application.exceptions import SheetAccessError
from timetabler.application.models import SheetSource, SpreadsheetProbe
from timetabler.application.ports.repositories import SheetSourceRepository
from timetabler.application.ports.sheet_reader import SheetValuesReader, SheetWorkbookExporter


class SheetsService:
    def __init__(
        self,
        sheet_sources: SheetSourceRepository,
        workbook_exporter: SheetWorkbookExporter,
        values_reader: SheetValuesReader,
    ) -> None:
        self.sheet_sources = sheet_sources
        self.workbook_exporter = workbook_exporter
        self.values_reader = values_reader
        self._events = logging.getLogger("events")

    async def list_sources(self) -> list[SheetSource]:
        return await self.sheet_sources.get_all()

    async def get_source(self, weekday: int) -> SheetSource | None:
        return await self.sheet_sources.get_by_weekday(weekday)

    async def set_spreadsheet(self, weekday: int, spreadsheet_id: str | None) -> None:
        await self.sheet_sources.set_spreadsheet(weekday, spreadsheet_id)
        state = "привязана" if spreadsheet_id else "отвязана"
        self._events.info("📊 Таблица для weekday=%s %s", weekday, state)

    async def mark_header(self, weekday: int, last_header: str) -> None:
        await self.sheet_sources.set_last_header(weekday, last_header)

    async def set_last_hash(self, weekday: int, last_hash: str) -> None:
        await self.sheet_sources.set_last_hash(weekday, last_hash)

    async def probe_spreadsheet(self, spreadsheet_id: str, a1_cell: str) -> SpreadsheetProbe:
        try:
            await self.values_reader.read_values(spreadsheet_id, a1_cell)
        except SheetAccessError as e:
            try:
                email = await self.values_reader.service_account_email()
            except SheetAccessError:
                email = None
            return SpreadsheetProbe(str(e), email)
        return SpreadsheetProbe(None, await self.values_reader.service_account_email())

    async def export_xlsx(self, for_date: date) -> bytes | None:
        source = await self.get_source(for_date.weekday())
        if not source or not source.spreadsheet_id:
            return None
        return await self.workbook_exporter.export_xlsx(source.spreadsheet_id)
