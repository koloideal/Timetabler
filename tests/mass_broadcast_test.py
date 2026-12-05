import asyncio
from datetime import UTC, datetime
from typing import cast

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import CopyMessage

from timetabler.application.config import MassBroadcastConfig
from timetabler.application.mass_broadcast.audience import (
    Audience,
    AudienceMode,
    AudienceService,
    AudienceSpec,
)
from timetabler.application.mass_broadcast.service import MassBroadcastService
from timetabler.application.ports.mass_sender import CopyResult
from timetabler.domain.groups import StudyGroup, course_of
from timetabler.domain.recipients import GroupChat, GroupChatStatus
from timetabler.domain.users import User
from timetabler.infrastructure.database.dao import GroupChatsDAO, StudyGroupsDAO, UsersDAO
from timetabler.presentation.admin_dialogs import build_admin_panel_dialog
from timetabler.presentation.messages.notifications import broadcast_report_text
from timetabler.presentation.telegram.mass_sender import TelegramMassSender

NOW = datetime.now(UTC)


def _sg(gid: int, alias: str | None=None) -> StudyGroup:
    return StudyGroup(group_id=gid, alias=alias, created_at=NOW)


GROUPS = [
    _sg(1124, "БУАиК после 9, 3 курс"),
    _sg(1126, "БУАиК после 9, 1 курс"),
    _sg(2124, "РиСПОИС, 3 курс"),
    _sg(2126, "РиСПОИС, 1 курс"),
    _sg(3125),
]


def _user(uid: int, groups, banned: bool=False, main=None) -> User:
    return User(
        user_id=uid, username=None, is_banned=banned, notifications_enabled=True,
        groups=list(groups), created_at=NOW, main_group=main,
    )


def _chat(cid: int, groups) -> GroupChat:
    return GroupChat(
        chat_id=cid, title="t", status=GroupChatStatus.ACTIVE, study_groups=list(groups),
        pin_enabled=False, pinned_message_ids=[], added_by_user_id=None,
        configured_by_user_id=None, created_at=NOW,
    )


class _UsersDAO:
    async def get_all(self):
        return [
            _user(1, [1124]), _user(2, [2126]), _user(3, []),
            _user(4, [1124], banned=True), _user(5, [1126, 2124]),
        ]


class _ChatsDAO:
    async def get_active(self):
        return [_chat(-1, [1124]), _chat(-2, [2126]), _chat(-3, [])]


class _GroupsDAO:
    async def get_all(self):
        return list(GROUPS)


def _audience() -> AudienceService:
    return AudienceService(
        cast(UsersDAO, _UsersDAO()),
        cast(GroupChatsDAO, _ChatsDAO()),
        cast(StudyGroupsDAO, _GroupsDAO()),
    )


def _resolve(**kw) -> Audience:
    return asyncio.run(_audience().resolve(AudienceSpec(**kw)))


def test_course_and_specialty_helpers() -> None:
    assert [course_of(g) for g in GROUPS] == [3, 1, 3, 1, 2]


def test_all_skips_banned_but_keeps_groupless_users_and_all_chats() -> None:
    a = _resolve(mode=AudienceMode.ALL)
    assert a.user_ids == [1, 2, 3, 5]
    assert a.chat_ids == [-1, -2, -3]


def test_without_chats_never_includes_chats() -> None:
    assert _resolve(mode=AudienceMode.ALL, include_chats=False).chat_ids == []


def test_courses_filter_users_and_chats() -> None:
    a = _resolve(mode=AudienceMode.COURSES, values=["1"])
    assert a.user_ids == [2, 5]
    assert a.chat_ids == [-2]


def test_specialties_filter() -> None:
    a = _resolve(mode=AudienceMode.SPECIALTIES, values=["1"])
    assert a.user_ids == [1, 5]
    assert a.chat_ids == [-1]


def test_groups_filter() -> None:
    a = _resolve(mode=AudienceMode.GROUPS, values=["2124"])
    assert a.user_ids == [5]
    assert a.chat_ids == []


def test_options_per_mode() -> None:
    svc = _audience()
    assert asyncio.run(svc.options(AudienceMode.COURSES)) == [
        ("1 курс", "1"), ("2 курс", "2"), ("3 курс", "3"),
    ]
    assert asyncio.run(svc.options(AudienceMode.SPECIALTIES))[0] == ("БУАиК", "1")


def test_min_groups_counts_watched_plus_main() -> None:
    a = _resolve(mode=AudienceMode.MIN_GROUPS, values=["1"])
    # u5: 2 группы > 1; остальные: 0-1
    assert a.user_ids == [5]
    assert a.chat_ids == []

    a = _resolve(mode=AudienceMode.MIN_GROUPS, values=["0"])
    # все не-баненные с хотя бы одной подпиской
    assert a.user_ids == [1, 2, 5]
    assert a.chat_ids == [-1, -2]


def test_min_groups_main_group_counts_as_subscription() -> None:
    class UsersDAO(_UsersDAO):
        async def get_all(self):
            return [_user(1, [], main=2124), _user(2, ["1124"], main=2126)]

    svc = AudienceService(UsersDAO(), _ChatsDAO(), _GroupsDAO())
    a = asyncio.run(svc.resolve(AudienceSpec(mode=AudienceMode.MIN_GROUPS, values=["1"])))
    # u1: 0+main=1 не проходит; u2: 1+main=2 проходит
    assert a.user_ids == [2]


class _Sender:
    def __init__(self, results=None, delay: float=0.0) -> None:
        self.calls = []
        self.results = results or {}
        self.delay = delay

    async def copy_to(self, chat_id, from_chat_id, message_ids):
        self.calls.append((chat_id, from_chat_id, message_ids))
        await asyncio.sleep(self.delay)
        return self.results.get(chat_id, CopyResult.OK)


class _Notifier:
    def __init__(self) -> None:
        self.texts = []

    async def notify_creator(self, text: str) -> None:
        self.texts.append(text)

    async def notify_broadcast_report(self, report) -> None:
        self.texts.append(broadcast_report_text(report))


class _Store:
    async def create(self, **kwargs):
        return 1

    async def delete(self, row_id) -> None:
        pass

    async def list_all(self):
        return []


def _service(sender: _Sender, notifier: _Notifier | None=None) -> MassBroadcastService:
    return MassBroadcastService(
        sender, notifier or _Notifier(), MassBroadcastConfig(send_interval_seconds=0), _Store()
    )


def test_job_runs_in_background_and_reports() -> None:
    async def run():
        notifier = _Notifier()
        sender = _Sender({2: CopyResult.BLOCKED, -1: CopyResult.FAILED})
        svc = _service(sender, notifier)
        job = svc.start(Audience([1, 2], [-1]), 99, [7], "все")
        assert job.running and svc.active() is job
        await job.task
        return job, sender, notifier, svc

    job, sender, notifier, svc = asyncio.run(run())
    assert (job.sent, job.blocked, job.failed) == (1, 1, 1)
    assert sender.calls == [(1, 99, [7]), (2, 99, [7]), (-1, 99, [7])]
    assert not job.running and svc.active() is None
    assert len(notifier.texts) == 1 and "Доставлено: 1 из 3" in notifier.texts[0]


def test_second_job_is_rejected_while_running() -> None:
    async def run():
        svc = _service(_Sender(delay=0.01))
        job = svc.start(Audience([1, 2, 3], []), 1, [1], "x")
        try:
            svc.start(Audience([1], []), 1, [1], "y")
        except RuntimeError:
            rejected = True
        else:
            rejected = False
        await job.task
        return rejected

    assert asyncio.run(run()) is True


def test_cancel_stops_remaining_recipients() -> None:
    async def run():
        sender = _Sender(delay=0.02)
        svc = _service(sender)
        job = svc.start(Audience(list(range(50)), []), 1, [1], "x")
        await asyncio.sleep(0.05)
        assert svc.cancel(job.id)
        await job.task
        return job

    job = asyncio.run(run())
    assert job.cancelled and 0 < job.done < 50


class _FakeBot:
    def __init__(self, *errors) -> None:
        self.errors = list(errors)
        self.calls = 0
        self.album_calls = 0

    async def copy_message(self, chat_id, from_chat_id, message_id):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)

    async def copy_messages(self, chat_id, from_chat_id, message_ids):
        self.calls += 1
        self.album_calls += 1
        if self.errors:
            raise self.errors.pop(0)


def _method() -> CopyMessage:
    return CopyMessage(chat_id=1, from_chat_id=2, message_id=3)


def _sender(*errors) -> tuple[TelegramMassSender, _FakeBot]:
    bot = _FakeBot(*errors)
    cfg = MassBroadcastConfig(max_retry_wait_seconds=0)
    return TelegramMassSender(bot, cfg), bot


def test_flood_wait_is_retried_not_failed() -> None:
    sender, bot = _sender(
        TelegramRetryAfter(_method(), "flood", 0),
        TelegramRetryAfter(_method(), "flood", 0),
    )
    assert asyncio.run(sender.copy_to(1, 2, [3])) == CopyResult.OK
    assert bot.calls == 3


def test_forbidden_is_blocked_and_bad_request_failed() -> None:
    s1, _ = _sender(TelegramForbiddenError(_method(), "blocked"))
    assert asyncio.run(s1.copy_to(1, 2, [3])) == CopyResult.BLOCKED
    s2, _ = _sender(TelegramBadRequest(_method(), "chat not found"))
    assert asyncio.run(s2.copy_to(1, 2, [3])) == CopyResult.FAILED


def test_album_uses_copy_messages() -> None:
    sender, bot = _sender()
    assert asyncio.run(sender.copy_to(1, 2, [3, 4, 5])) == CopyResult.OK
    assert bot.album_calls == 1


def test_admin_dialog_with_broadcast_windows_builds() -> None:
    build_admin_panel_dialog()


def test_user_in_several_selected_groups_is_counted_once() -> None:
    a = _resolve(mode=AudienceMode.GROUPS, values=["1126", "2124"])
    assert a.user_ids == [5]
    a = _resolve(mode=AudienceMode.COURSES, values=["1", "3"])
    assert a.user_ids.count(5) == 1 and len(a.user_ids) == len(set(a.user_ids))


def test_job_dedups_repeated_recipients() -> None:
    async def run():
        sender = _Sender()
        svc = _service(sender)
        job = svc.start(Audience([1, 1, 2], [-5, -5]), 1, [1], "x")
        await job.task
        return job, sender

    job, sender = asyncio.run(run())
    assert [c[0] for c in sender.calls] == [1, 2, -5]
    assert job.total == 3


def test_scheduled_job_fires_and_sends() -> None:
    async def run():
        svc = MassBroadcastService(_Sender(), _Notifier(), MassBroadcastConfig(send_interval_seconds=0), _Store())
        run_at = datetime.now(UTC)
        job = svc.schedule(Audience([1, 2], []), 1, [1], "x", run_at)
        assert job.scheduled_for == run_at
        assert svc.active() is None  # ещё не отправляет
        assert svc.scheduled() is job
        await job.task
        return job
    job = asyncio.run(run())
    assert job.sent == 2
    assert job.finished_at is not None


def test_scheduled_job_cancelled_before_fire() -> None:
    async def run():
        from datetime import timedelta
        svc = MassBroadcastService(_Sender(), _Notifier(), MassBroadcastConfig(send_interval_seconds=0), _Store())
        run_at = datetime.now(UTC) + timedelta(seconds=5)
        job = svc.schedule(Audience([1], []), 1, [1], "x", run_at)
        svc.cancel(job.id)
        job.task.cancel()
        try:
            await job.task
        except asyncio.CancelledError:
            pass
        return job
    job = asyncio.run(run())
    assert job.sent == 0


def test_task_cancellation_keeps_job_alive_for_restore() -> None:
    async def run():
        from datetime import timedelta
        svc = _service(_Sender())
        job = svc.schedule(
            Audience([1], []), 1, [1], "x",
            datetime.now(UTC) + timedelta(hours=1),
        )
        job.task.cancel()
        try:
            await job.task
        except asyncio.CancelledError:
            pass
        return job
    job = asyncio.run(run())
    assert not job.cancelled and job.finished_at is None
