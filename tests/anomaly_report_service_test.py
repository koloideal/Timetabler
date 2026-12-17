import asyncio
from datetime import UTC, date, datetime

from timetabler.application.config import CreatorConfig, RevisionsConfig
from timetabler.application.models import RevisionAnomalyReport, UserDeliveryState
from timetabler.application.ports import ChatDelivery
from timetabler.application.scheduling.anomaly_reports import RevisionAnomalyReportService
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule_anomalies import ScheduleAnomalyKind
from timetabler.domain.users import User
from tests.schedule_anomalies_test import lesson

FOR_DATE = date(2026, 11, 5)


def revision(status=RevisionStatus.ANOMALY_REVIEW) -> Revision:
    return Revision(
        id=7,
        for_date=FOR_DATE,
        weekday=3,
        header=None,
        content_hash="h",
        group_hashes={},
        base_audiences={},
        kind=RevisionKind.EDIT,
        changed_groups=[2124],
        diff={},
        parent_revision_id=None,
        status=status,
        stable_polls=0,
        detected_at=datetime.now(UTC),
        settled_at=datetime.now(UTC),
        published_at=None,
    )


def user(user_id: int, *, admin: bool=False) -> User:
    return User(
        user_id=user_id,
        username=f"u{user_id}",
        is_banned=False,
        notifications_enabled=True,
        groups=[],
        created_at=datetime.now(UTC),
        is_schedule_admin=admin,
    )


class FakeRevisions:
    def __init__(self, rev: Revision, entries) -> None:
        self.revision = rev
        self.entries = list(entries)
        self.reported_at = None

    async def get_by_id(self, revision_id):
        return self.revision if revision_id == self.revision.id else None

    async def get_entries(self, revision_id):
        return list(self.entries)

    async def mark_anomaly_reported(self, revision_id, reported_at):
        self.reported_at = reported_at
        self.revision.anomaly_reported_at = reported_at
        return self.revision


class FakeAdmins:
    def __init__(self, users) -> None:
        self.users = list(users)

    async def get_schedule_admins(self, creator_id: int):
        return [
            u for u in self.users
            if u.is_effective_schedule_admin(creator_id)
        ]


class FakeDeliveryStates:
    def __init__(self) -> None:
        self.blocked = {}

    async def get_state(self, user_id):
        return UserDeliveryState(user_id, self.blocked.get(user_id, False))

    async def set_bot_blocked(self, user_id, blocked):
        self.blocked[user_id] = blocked


class FakeAdminNotifier:
    def __init__(self, forbidden=()) -> None:
        self.forbidden = set(forbidden)
        self.sent = []

    async def notify_anomaly_report(self, chat_id, report):
        self.sent.append((chat_id, report))
        if chat_id in self.forbidden:
            return ChatDelivery(failed=True, forbidden=True)
        return ChatDelivery(message_id=100 + chat_id)


def service_for(revs, admins, notifier) -> RevisionAnomalyReportService:
    states = FakeDeliveryStates()
    service = RevisionAnomalyReportService(
        revs,
        revs,
        admins,
        states,
        notifier,
        CreatorConfig(7),
        RevisionsConfig(send_delay_seconds=0),
    )
    service.test_states = states
    return service


def test_inspect_detects_structured_anomalies() -> None:
    entries = [
        lesson(subject="Математика"),
        lesson(subject="Физика", position=2),
    ]
    revs = FakeRevisions(revision(), entries)
    service = service_for(revs, FakeAdmins([]), FakeAdminNotifier())

    report = asyncio.run(service.inspect(revs.revision, 600))

    assert report.has_blocking_anomalies
    assert any(a.kind == ScheduleAnomalyKind.GROUP_TIME_OVERLAP for a in report.anomalies)
    assert report.review_seconds == 600


def test_ensure_reported_sends_to_schedule_admins_and_marks_revision() -> None:
    revs = FakeRevisions(revision(), [])
    notifier = FakeAdminNotifier()
    admins = FakeAdmins([user(7), user(99, admin=True), user(100)])
    service = service_for(revs, admins, notifier)
    report = RevisionAnomalyReport(revs.revision, (), 600, datetime.now(UTC))

    assert asyncio.run(service.ensure_reported(report)) is True

    assert {chat_id for chat_id, _ in notifier.sent} == {7, 99}
    assert revs.reported_at is not None

    assert asyncio.run(service.ensure_reported(report)) is True
    assert len(notifier.sent) == 2


def test_forbidden_admin_is_marked_blocked_and_impossible_delivery_is_not_retried() -> None:
    revs = FakeRevisions(revision(), [])
    notifier = FakeAdminNotifier(forbidden={99})
    admins = FakeAdmins([user(99, admin=True)])
    service = service_for(revs, admins, notifier)
    report = RevisionAnomalyReport(revs.revision, (), 600, datetime.now(UTC))

    assert asyncio.run(service.ensure_reported(report)) is True

    assert service.test_states.blocked[99] is True
    assert revs.reported_at is not None
