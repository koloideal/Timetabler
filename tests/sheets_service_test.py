import asyncio

from timetabler.application.exceptions import SheetAccessError
from timetabler.application.scheduling.sheets import SheetsService


class _Reader:
    def __init__(self, error=None):
        self.error = error

    async def read_values(self, spreadsheet_id, a1_range):
        if self.error:
            raise self.error
        return []

    async def service_account_email(self):
        return "service@example.com"


class _Sources:
    async def get_all(self):
        return []

    async def get_by_weekday(self, weekday):
        return None

    async def set_spreadsheet(self, weekday, spreadsheet_id):
        pass

    async def set_last_header(self, weekday, last_header):
        pass

    async def set_last_hash(self, weekday, last_hash):
        pass


class _Exporter:
    async def export_xlsx(self, spreadsheet_id):
        return b""


def test_probe_spreadsheet_success_returns_service_account():
    async def run():
        service = SheetsService(_Sources(), _Exporter(), _Reader())
        probe = await service.probe_spreadsheet("sheet", "A1")
        assert probe.ok
        assert probe.service_account_email == "service@example.com"

    asyncio.run(run())


def test_probe_spreadsheet_access_error_keeps_service_account_hint():
    async def run():
        service = SheetsService(
            _Sources(), _Exporter(), _Reader(SheetAccessError("нет доступа"))
        )
        probe = await service.probe_spreadsheet("sheet", "A1")
        assert not probe.ok
        assert probe.error == "нет доступа"
        assert probe.service_account_email == "service@example.com"

    asyncio.run(run())
