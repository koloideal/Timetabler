from collections.abc import Mapping
import asyncio
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import timetabler.application.scheduling.poller as poller_module
from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import AppConfig
from timetabler.application.exceptions import TimetableParseError
from timetabler.application.models import SheetsSettings
from timetabler.application.ports import CreatorNotifier, UnitOfWork
from timetabler.application.ports.repositories import (
    ChatMessageRepository,
    DeliveryRepository,
    FeedbackLinkRepository,
    RevisionReadRepository,
    SentMessageRepository,
)
from timetabler.application.scheduling.detection.service import DetectRevision
from timetabler.application.scheduling.poller import PollingState, SheetsPoller
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.publishing.withdraw_day import WithdrawDay
from timetabler.bootstrap.scheduler import SheetsPollingRunner
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus


def _today() -> date:
    return datetime.now(ZoneInfo(AppConfig().revisions.update_timezone)).date()


def _settling(for_date: date, status: RevisionStatus=RevisionStatus.SETTLING) -> Revision:
    return Revision(
        id=1, for_date=for_date, weekday=for_date.weekday(), header=None,
        content_hash="h", group_hashes={}, base_audiences={}, kind=RevisionKind.EDIT,
        changed_groups=[1], diff={}, parent_revision_id=None,
        status=status, stable_polls=0, detected_at=datetime.now(UTC),
        settled_at=None, published_at=None,
    )


class _Settings:
    def __init__(self) -> None:
        self.values = {}

    async def get_sheets_settings(self):
        return SheetsSettings("A1:I200", "A1", 180, 3600, False)

    async def set(self, key, value) -> None:
        self.values[key] = value

    async def get(self, key):
        return self.values.get(key)


class _Detection:
    def __init__(self, error=None) -> None:
        self.polled: list[date] = []
        self.error = error

    async def execute(self, for_date):
        self.polled.append(for_date)
        if self.error:
            raise self.error
        return None


class _Notifier:
    def __init__(self) -> None:
        self.errors = []

    async def notify_error(self, title, details: str="") -> None:
        self.errors.append((title, details))


class _Publish:
    async def execute(self, revision) -> None:
        pass


class _Withdraw:
    def __init__(self) -> None:
        self.withdrawn: list[date] = []

    async def execute(self, for_date) -> None:
        self.withdrawn.append(for_date)


class _Revisions:
    def __init__(self, settling, session: "_Session", hidden=()) -> None:
        self.settling = settling
        self.session = session
        self.hidden = list(hidden)

    async def get_by_status(self, status):
        active_statuses = {RevisionStatus.SETTLING, RevisionStatus.ANOMALY_REVIEW}
        if status in active_statuses:
            return [r for r in self.settling if r.status == status]
        return []

    async def get_hidden_dates(self, since):
        if self.session.closed:
            raise RuntimeError("session used after commit")
        return [d for d in self.hidden if d >= since]


class _Session:
    def __init__(self) -> None:
        self.closed = False

    async def commit(self) -> None:
        self.closed = True


class _Scope:
    def __init__(self, services: Mapping[type, object]) -> None:
        self.services = services

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, cls):
        return self.services[cls]


class _JanitorDao:
    def __init__(self) -> None:
        self.deleted = 0

    async def delete_before(self, cutoff):
        return self.deleted


class _Container:
    def __init__(self, settling, error=None, hidden=()) -> None:
        self.detection = _Detection(error)
        self.notifier = _Notifier()
        self.broadcast = _Withdraw()
        session = _Session()
        self.state = PollingState()
        self.services = {
            CreatorNotifier: self.notifier,
            SettingsService: _Settings(),
            DetectRevision: self.detection,
            PublishRevision: _Publish(),
            WithdrawDay: self.broadcast,
            RevisionReadRepository: _Revisions(settling, session, hidden),
            UnitOfWork: session,
            AppConfig: AppConfig(),
            SentMessageRepository: _JanitorDao(),
            DeliveryRepository: _JanitorDao(),
            ChatMessageRepository: _JanitorDao(),
            FeedbackLinkRepository: _JanitorDao(),
        }

    async def get(self, cls):
        return self.services[cls]

    def __call__(self) -> _Scope:
        self.services[UnitOfWork].closed = False
        return _Scope(self.services)


def _poller(container: _Container) -> SheetsPoller:
    services = container.services
    services[UnitOfWork].closed = False
    return SheetsPoller(
        app_config=services[AppConfig],
        settings_service=services[SettingsService],
        detection=services[DetectRevision],
        publish_revision=services[PublishRevision],
        withdraw_day=services[WithdrawDay],
        revisions=services[RevisionReadRepository],
        uow=services[UnitOfWork],
        sent_messages=services[SentMessageRepository],
        deliveries=services[DeliveryRepository],
        chat_messages=services[ChatMessageRepository],
        feedback_links=services[FeedbackLinkRepository],
        notifier=services[CreatorNotifier],
        state=container.state,
    )


class _NoonDatetime:
    """Полдень по бизнес-таймзоне — вне ночного режима, дата не важна."""

    @classmethod
    def now(cls, tz=None) -> datetime:
        return datetime(2026, 11, 28, 12, 0, tzinfo=tz)

    @classmethod
    def fromisoformat(cls, value) -> datetime:
        return datetime.fromisoformat(value)


def test_poll_interval_is_normal_without_settling(monkeypatch) -> None:
    monkeypatch.setattr(poller_module, "datetime", _NoonDatetime)
    container = _Container([])
    delay = asyncio.run(_poller(container).poll_once())
    assert delay == 180


def test_poll_speeds_up_while_revision_is_settling() -> None:
    container = _Container([_settling(_today())])
    delay = asyncio.run(_poller(container).poll_once())
    assert delay == AppConfig().revisions.settle_poll_seconds


def test_settling_day_outside_window_is_still_polled() -> None:
    far = _today() + timedelta(days=5)
    container = _Container([_settling(far)])
    delay = asyncio.run(_poller(container).poll_once())
    assert far in container.detection.polled
    assert delay == AppConfig().revisions.settle_poll_seconds


def test_anomaly_review_day_is_polled_at_settle_interval() -> None:
    far = _today() + timedelta(days=5)
    container = _Container([_settling(far, RevisionStatus.ANOMALY_REVIEW)])
    delay = asyncio.run(_poller(container).poll_once())
    assert far in container.detection.polled
    assert delay == AppConfig().revisions.settle_poll_seconds


def test_parse_error_is_sent_to_creator_once_until_it_changes() -> None:
    async def run():
        container = _Container([], error=TimetableParseError("Строка 5: непонятное время"))
        await _poller(container).poll_once()
        await _poller(container).poll_once()
        return container.notifier.errors

    errors = asyncio.run(run())
    titles = [t for t, _ in errors]
    assert len(set(titles)) == len(titles) and titles
    assert all("Ошибка разбора таблицы" in t for t in titles)
    assert errors[0][1] == "Строка 5: непонятное время"


def test_hidden_days_are_withdrawn_each_cycle() -> None:
    today = _today()
    container = _Container([], hidden=[today - timedelta(days=1), today])
    asyncio.run(_poller(container).poll_once())
    assert container.broadcast.withdrawn == [today]


def test_hidden_far_day_is_polled_every_cycle() -> None:
    far = _today() + timedelta(days=5)
    container = _Container([], hidden=[far])
    poller = _poller(container)
    poller.state.last_lookahead = float("inf")
    asyncio.run(poller.poll_once())
    assert far in container.detection.polled


def test_is_night_wraps_over_midnight() -> None:
    from timetabler.application.scheduling.poller import is_night
    assert is_night(datetime(2026, 11, 27, 23, 0), 23, 6)
    assert is_night(datetime(2026, 11, 27, 3, 30), 23, 6)
    assert not is_night(datetime(2026, 11, 27, 12, 0), 23, 6)
    assert not is_night(datetime(2026, 11, 27, 22, 59), 23, 6)
    assert is_night(datetime(2026, 11, 27, 5, 59), 23, 6)
    assert not is_night(datetime(2026, 11, 27, 6, 0), 23, 6)


def test_heartbeat_written_on_successful_poll() -> None:
    container = _Container([])
    asyncio.run(_poller(container).poll_once())
    settings = container.services[SettingsService]
    assert settings.values.get(AppConfig().poller.heartbeat_key)


def test_janitor_runs_once_per_day() -> None:
    container = _Container([])
    sm_dao = container.services[SentMessageRepository]
    sm_dao.deleted = 5
    asyncio.run(_poller(container).poll_once())
    first = container.state.last_janitor
    assert first is not None
    asyncio.run(_poller(container).poll_once())
    assert container.state.last_janitor == first


def test_alert_if_stale_notifies_after_threshold() -> None:
    async def run():
        container = _Container([])
        poller = SheetsPollingRunner(container)
        poller._started -= AppConfig().poller.heartbeat_alert_seconds + 1
        old = datetime.now(UTC) - timedelta(seconds=4000)
        container.services[SettingsService].values[
            AppConfig().poller.heartbeat_key
        ] = old.isoformat()
        await poller._alert_if_stale(AppConfig())
        return container.notifier.errors

    errors = asyncio.run(run())
    assert len(errors) == 1
    assert "Поллер" in errors[0][0]


def test_alert_if_stale_silent_when_fresh() -> None:
    async def run():
        container = _Container([])
        poller = SheetsPollingRunner(container)
        poller._started -= AppConfig().poller.heartbeat_alert_seconds + 1
        container.services[SettingsService].values[
            AppConfig().poller.heartbeat_key
        ] = datetime.now(UTC).isoformat()
        await poller._alert_if_stale(AppConfig())
        return container.notifier.errors

    assert asyncio.run(run()) == []
