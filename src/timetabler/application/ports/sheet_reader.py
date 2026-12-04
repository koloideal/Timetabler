from typing import Protocol

from timetabler.application.ports.schedule_parser import CellValue


class SheetValuesReader(Protocol):
    async def read_values(
        self, spreadsheet_id: str, a1_range: str
    ) -> list[list[CellValue]]: ...

    async def service_account_email(self) -> str | None: ...


class SheetWorkbookExporter(Protocol):
    async def export_xlsx(self, spreadsheet_id: str) -> bytes: ...
