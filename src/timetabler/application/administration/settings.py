from timetabler.application.config import SheetsSettingsConfig
from timetabler.application.models import SheetsSettings
from timetabler.application.ports.repositories import SettingsRepository


class SettingsService:
    def __init__(self, settings_dao: SettingsRepository, config: SheetsSettingsConfig) -> None:
        self.settings_dao = settings_dao
        self.config = config

    async def get_sheets_settings(self) -> SheetsSettings:
        return SheetsSettings(
            schedule_range=(
                await self.settings_dao.get(self.config.schedule_range_key)
                or self.config.default_schedule_range
            ),
            date_cell=(
                await self.settings_dao.get(self.config.date_cell_key)
                or self.config.default_date_cell
            ),
            poll_interval_seconds=int(
                await self.settings_dao.get(self.config.poll_interval_key)
                or self.config.default_poll_interval_seconds
            ),
            lookahead_poll_seconds=int(
                await self.settings_dao.get(self.config.lookahead_poll_key)
                or self.config.default_lookahead_poll_seconds
            ),
            require_confirmation=bool(
                await self.settings_dao.get(self.config.confirmation_key) == "1"
            ),
            anomaly_review_seconds=int(
                await self.settings_dao.get(self.config.anomaly_review_key)
                or self.config.default_anomaly_review_seconds
            ),
        )

    async def set(self, key: str, value: str | None) -> None:
        await self.settings_dao.set(key, value)

    async def get(self, key: str) -> str | None:
        return await self.settings_dao.get(key)
