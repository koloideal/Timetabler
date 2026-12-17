import logging
from datetime import UTC, date, datetime, timedelta
from time import monotonic
from zoneinfo import ZoneInfo

from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import AppConfig, PollerConfig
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
    RevisionReadRepository,
    SentMessageRepository,
)
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.scheduling.detection.service import DetectRevision
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.publishing.withdraw_day import WithdrawDay
from timetabler.domain.revisions import RevisionStatus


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


class PollingState:
    def __init__(self) -> None:
        self.errors: dict[date, str] = {}
        self.last_lookahead = -float("inf")
        self.last_janitor: date | None = None


class SheetsPoller:
    def __init__(
        self,
        app_config: AppConfig,
        settings_service: SettingsService,
        detection: DetectRevision,
        publish_revision: PublishRevision,
        withdraw_day: WithdrawDay,
        revisions: RevisionReadRepository,
        uow: UnitOfWork,
        sent_messages: SentMessageRepository,
        deliveries: DeliveryRepository,
        chat_messages: ChatMessageRepository,
        feedback_links: FeedbackLinkRepository,
        notifier: CreatorNotifier,
        state: PollingState,
    ) -> None:
        self.app_config = app_config
        self.settings_service = settings_service
        self.detection = detection
        self.publish_revision = publish_revision
        self.withdraw_day = withdraw_day
        self.revisions = revisions
        self.uow = uow
        self.sent_messages = sent_messages
        self.deliveries = deliveries
        self.chat_messages = chat_messages
        self.feedback_links = feedback_links
        self.notifier = notifier
        self.state = state
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")

    async def poll_once(self) -> int:
        app_config = self.app_config
        settings_service = self.settings_service
        detection = self.detection
        publish_revision = self.publish_revision
        withdraw_day = self.withdraw_day
        revisions = self.revisions

        settings = await settings_service.get_sheets_settings()
        poll_interval = settings.poll_interval_seconds

        approved = await revisions.get_by_status(RevisionStatus.APPROVED)

        today = schedule_today(app_config.revisions.update_timezone)
        days = ([today] if today.weekday() < 6 else []) + [next_study_day(today)]
        if monotonic() - self.state.last_lookahead >= settings.lookahead_poll_seconds:
            self.state.last_lookahead = monotonic()
            far = lookahead_day(today)
            if far not in days:
                days.append(far)
        for status in (RevisionStatus.SETTLING, RevisionStatus.ANOMALY_REVIEW):
            for rev in await revisions.get_by_status(status):
                if rev.for_date >= today and rev.for_date not in days:
                    days.append(rev.for_date)
        for hidden_date in await revisions.get_hidden_dates(today):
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
            r.for_date
            for status in (RevisionStatus.SETTLING, RevisionStatus.ANOMALY_REVIEW)
            for r in await revisions.get_by_status(status)
        }
        settling_active = bool(settling_dates & set(days))
        if settling_active:
            poll_interval = min(
                poll_interval, app_config.revisions.settle_poll_seconds
            )

        hidden_dates = await revisions.get_hidden_dates(today)

        poller_cfg = app_config.poller
        try:
            await self._janitor(today, poller_cfg)
        except Exception:
            self._logger.exception("Janitor cleanup failed")
        await settings_service.set(
            poller_cfg.heartbeat_key,
            datetime.now(UTC).isoformat(),
        )

        await self.uow.commit()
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

    async def _janitor(self, today: date, cfg: PollerConfig) -> None:
        if self.state.last_janitor == today:
            return
        self.state.last_janitor = today
        cutoff_date = today - timedelta(days=cfg.janitor_retention_days)
        cutoff_dt = datetime.now(UTC) - timedelta(
            days=cfg.janitor_retention_days
        )
        sent_dao = self.sent_messages
        deliveries_dao = self.deliveries
        chat_messages_dao = self.chat_messages
        feedback_links_dao = self.feedback_links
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

    async def _log_error_once(self, key: date, message: str, title: str) -> None:
        if self.state.errors.get(key) != message:
            self.state.errors[key] = message
            self._logger.error("Sheets poll failed (%s): %s", key, message)
            suffix = f" · {key:%d.%m.%Y}" if isinstance(key, date) else ""
            await self._notify(f"{title}{suffix}", message)

    async def _notify(self, title: str, details: str) -> None:
        try:
            await self.notifier.notify_error(title, details)
        except NotificationError:
            self._logger.exception("Cannot send error notice to creator")

    def _clear_error(self, key: date) -> None:
        if key in self.state.errors:
            del self.state.errors[key]
            self._logger.info("Sheets poll recovered (%s)", key)
