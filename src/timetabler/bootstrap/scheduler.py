import asyncio
import logging
from datetime import UTC, datetime
from time import monotonic

from dishka import AsyncContainer

from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import AppConfig
from timetabler.application.exceptions import (
    NotificationError,
    SheetAccessError,
    TimetableParseError,
)
from timetabler.application.ports import CreatorNotifier
from timetabler.application.scheduling.poller import SheetsPoller


class SheetsPollingRunner:
    def __init__(self, container: AsyncContainer) -> None:
        self.container = container
        self._logger = logging.getLogger(__name__)
        self._started = monotonic()
        self._last_hb_alert = -float("inf")

    async def run(self) -> None:
        app_config = await self.container.get(AppConfig)
        delay = app_config.sheets_settings.default_poll_interval_seconds
        while True:
            try:
                async with self.container() as scope:
                    delay = await (await scope.get(SheetsPoller)).poll_once()
            except (
                SheetAccessError,
                TimetableParseError,
                NotificationError,
                OSError,
            ) as e:
                self._logger.exception("Sheets poll cycle failed")
                await self._notify("Сбой цикла опроса", f"{type(e).__name__}: {e}")
            except Exception as e:
                self._logger.exception("Sheets poll cycle crashed unexpectedly")
                await self._notify("Сбой цикла опроса", f"{type(e).__name__}: {e}")
            await self._alert_if_stale(app_config)
            await asyncio.sleep(delay)

    async def _alert_if_stale(self, app_config: AppConfig) -> None:
        cfg = app_config.poller
        if monotonic() - self._started < cfg.heartbeat_alert_seconds:
            return
        try:
            async with self.container() as scope:
                settings = await scope.get(SettingsService)
                raw = await settings.get(cfg.heartbeat_key)
        except Exception:
            self._logger.exception("Heartbeat read failed")
            return
        if not raw:
            return
        try:
            last = datetime.fromisoformat(raw)
        except ValueError:
            return
        age = (datetime.now(UTC) - last).total_seconds()
        if age < cfg.heartbeat_alert_seconds:
            return
        if monotonic() - self._last_hb_alert < cfg.heartbeat_alert_repeat_seconds:
            return
        self._last_hb_alert = monotonic()
        await self._notify(
            "💔 Поллер не опрашивает таблицы",
            f"Последний успешный цикл {int(age // 60)} мин назад — проверь сервис",
        )

    async def _notify(self, title: str, details: str) -> None:
        try:
            notifier = await self.container.get(CreatorNotifier)
            await notifier.notify_error(title, details)
        except NotificationError:
            self._logger.exception("Cannot send error notice to creator")
