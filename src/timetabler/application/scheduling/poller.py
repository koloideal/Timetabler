import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from time import monotonic
from zoneinfo import ZoneInfo

from dishka import AsyncContainer

from timetabler.application.administration.settings import SettingsService
from timetabler.application.exceptions import (
    NotificationError,
    SheetAccessError,
    TimetableParseError,
)
from timetabler.application.ports import CreatorNotifier
from timetabler.application.ports.repositories import (
    ChatMessageRepository,
    DeliveryRepository,
    FeedbackLinkRepository,
    SentMessageRepository,
)
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.scheduling.detection.service import DetectRevision
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.publishing.withdraw_day import WithdrawDay
from timetabler.application.scheduling.revisions import RevisionService
from timetabler.domain.revisions import RevisionStatus
from timetabler.application.config import AppConfig, PollerConfig


def schedule_today(tz_name: str) -> date:
    return datetime.now(ZoneInfo(tz_name)).date()


def next_study_day(today: date) -> date:
    next_day = today + timedelta(days=1)
    if next_day.weekday() == 6:
        next_day += timedelta(days=1)
    return next_day


def lookahead_day(today: date) -> date:
    return next_study_day(next_study_day(today))


def is_night(now: datetime, start_hour: int, end_hour: int) -> bool:
    hour = now.hour
    if start_hour < end_hour:
        return start_hour <= hour < end_hour
    return hour >= start_hour or hour < end_hour


class SheetsPoller:
    def __init__(self, container: AsyncContainer) -> None:
        self.container = container
        self._errors: dict[date, str] = {}
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")
        self._last_lookahead = -float("inf")
        self._last_janitor: date | None = None
        self._started = monotonic()
        self._last_hb_alert = -float("inf")

    async def run(self) -> None:
        app_config = await self.container.get(AppConfig)
        delay = app_config.sheets_settings.default_poll_interval_seconds
        while True:
            try:
                delay = await self.poll_once()
            except (
                SheetAccessError,
                TimetableParseError,
                NotificationError,
                OSError,
            ) as e:
                self._logger.exception("Sheets poll cycle failed")
                await self._notify(
                    "Сбой цикла опроса", f"{type(e).__name__}: {e}"
                )
            except Exception as e:
                self._logger.exception("Sheets poll cycle crashed unexpectedly")
                await self._notify(
                    "Сбой цикла опроса", f"{type(e).__name__}: {e}"
                )
            await self._alert_if_stale(app_config.poller)
            await asyncio.sleep(delay)

    async def poll_once(self) -> int:
        app_config = await self.container.get(AppConfig)
        async with self.container() as scope:
            settings_service: SettingsService = await scope.get(SettingsService)
            detection: DetectRevision = await scope.get(DetectRevision)
            publish_revision: PublishRevision = await scope.get(PublishRevision)
            withdraw_day: WithdrawDay = await scope.get(WithdrawDay)
            revision_service: RevisionService = await scope.get(RevisionService)

            settings = await settings_service.get_sheets_settings()
            poll_interval = settings.poll_interval_seconds

            approved = await revision_service.get_by_status(RevisionStatus.APPROVED)

            today = schedule_today(app_config.revisions.update_timezone)
            days = ([today] if today.weekday() < 6 else []) + [next_study_day(today)]
            if monotonic() - self._last_lookahead >= settings.lookahead_poll_seconds:
                self._last_lookahead = monotonic()
                far = lookahead_day(today)
                if far not in days:
                    days.append(far)
            for rev in await revision_service.get_by_status(RevisionStatus.SETTLING):
                if rev.for_date >= today and rev.for_date not in days:
                    days.append(rev.for_date)
            for hidden_date in await revision_service.get_hidden_dates(today):
                if hidden_date not in days:
                    days.append(hidden_date)
            for for_date in days:
                try:
                    revision = await detection.execute(for_date)
                except (SheetAccessError, TimetableParseError) as e:
                    title = (
                        "Ошибка разбора таблицы"
                        if isinstance(e, TimetableParseError)
                        else "Таблица недоступна"
                    )
                    await self._log_error_once(for_date, f"{e}", title)
                except Exception as e:
                    self._logger.exception("Unexpected poll failure for %s", for_date)
                    await self._log_error_once(
                        for_date, f"{type(e).__name__}: {e}", "Сбой опроса"
                    )
                else:
                    self._clear_error(for_date)
                    if revision is not None:
                        approved.append(revision)

            settling_dates = {
                r.for_date for r in await revision_service.get_by_status(RevisionStatus.SETTLING)
            }
            settling_active = bool(settling_dates & set(days))
            if settling_active:
                poll_interval = min(
                    poll_interval, app_config.revisions.settle_poll_seconds
                )

            hidden_dates = await revision_service.get_hidden_dates(today)

            poller_cfg = app_config.poller
            try:
                await self._janitor(scope, today, poller_cfg)
            except Exception:
                self._logger.exception("Janitor cleanup failed")
            await settings_service.set(
                poller_cfg.heartbeat_key,
                datetime.now(UTC).isoformat(),
            )

            await (await scope.get(UnitOfWork)).commit()
            for revision in approved:
                await publish_revision.execute(revision)
            for for_date in hidden_dates:
                await withdraw_day.execute(for_date)

        now_local = datetime.now(ZoneInfo(app_config.revisions.update_timezone))
        if not settling_active and is_night(
            now_local, poller_cfg.night_start_hour, poller_cfg.night_end_hour
        ):
            poll_interval = max(poll_interval, poller_cfg.night_poll_seconds)
        return poll_interval

    async def _janitor(self, scope: AsyncContainer, today: date, cfg: PollerConfig) -> None:
        if self._last_janitor == today:
            return
        self._last_janitor = today
        cutoff_date = today - timedelta(days=cfg.janitor_retention_days)
        cutoff_dt = datetime.now(UTC) - timedelta(
            days=cfg.janitor_retention_days
        )
        sent_dao: SentMessageRepository = await scope.get(SentMessageRepository)
        deliveries_dao: DeliveryRepository = await scope.get(DeliveryRepository)
        chat_messages_dao: ChatMessageRepository = await scope.get(ChatMessageRepository)
        feedback_links_dao: FeedbackLinkRepository = await scope.get(FeedbackLinkRepository)
        removed_messages = await sent_dao.delete_before(cutoff_date)
        removed_deliveries = await deliveries_dao.delete_before(cutoff_dt)
        removed_chat_messages = await chat_messages_dao.delete_before(
            datetime.now(UTC) - timedelta(days=cfg.chat_log_retention_days)
        )
        removed_feedback_links = await feedback_links_dao.delete_before(
            datetime.now(UTC) - timedelta(days=cfg.feedback_link_retention_days)
        )
        if removed_messages or removed_deliveries or removed_chat_messages or removed_feedback_links:
            self._events.info(
                "🧹 Джанитор: sent_messages %s, deliveries %s (старше %s дней), "
                "chat_messages %s (старше %s дней), feedback_links %s (старше %s дней)",
                removed_messages,
                removed_deliveries,
                cfg.janitor_retention_days,
                removed_chat_messages,
                cfg.chat_log_retention_days,
                removed_feedback_links,
                cfg.feedback_link_retention_days,
            )

    async def _alert_if_stale(self, cfg: PollerConfig) -> None:
        if monotonic() - self._started < cfg.heartbeat_alert_seconds:
            return
        try:
            async with self.container() as scope:
                settings_service: SettingsService = await scope.get(SettingsService)
                raw = await settings_service.get(cfg.heartbeat_key)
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

    async def _log_error_once(self, key: date, message: str, title: str) -> None:
        if self._errors.get(key) != message:
            self._errors[key] = message
            self._logger.error("Sheets poll failed (%s): %s", key, message)
            suffix = f" · {key:%d.%m.%Y}" if isinstance(key, date) else ""
            await self._notify(f"{title}{suffix}", message)

    async def _notify(self, title: str, details: str) -> None:
        try:
            notifier = await self.container.get(CreatorNotifier)
            await notifier.notify_error(title, details)
        except NotificationError:
            self._logger.exception("Cannot send error notice to creator")

    def _clear_error(self, key: date) -> None:
        if key in self._errors:
            del self._errors[key]
            self._logger.info("Sheets poll recovered (%s)", key)
