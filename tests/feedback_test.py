import asyncio

from timetabler.application.administration.feedback import FeedbackService
from timetabler.application.config import CreatorConfig
from timetabler.application.exceptions import NotificationError
from timetabler.domain.users import UserRole


class FakeLinks:
    def __init__(self):
        self.rows = []

    async def add(self, copy_message_id, user_id, original_message_id):
        self.rows.append((copy_message_id, user_id, original_message_id))

    async def get(self, copy_message_id):
        for row in self.rows:
            if row[0] == copy_message_id:
                return (row[1], row[2])
        return None


class FakeUsers:
    def __init__(self, user=None):
        self.user = user

    async def get_by_id(self, user_id):
        return self.user


class FakeCopier:
    def __init__(self, copy_id=777):
        self.copy_id = copy_id
        self.calls = []

    async def copy_message(self, from_chat_id, message_id, to_chat_id):
        self.calls.append((from_chat_id, message_id, to_chat_id))
        return self.copy_id


class FakeNotifier:
    def __init__(self, fail=False):
        self.notices = []
        self.fail = fail

    async def notify_feedback(self, notice, reply_to_message_id):
        if self.fail:
            raise NotificationError("boom")
        self.notices.append((notice, reply_to_message_id))


def _service(copier, notifier, user=None):
    return FeedbackService(
        FakeLinks(), FakeUsers(user), copier, notifier, CreatorConfig(creator_id=999)
    )


class _User:
    role = UserRole.TEACHER
    groups = [2123]
    teachers = ["Иванов"]


def test_submit_copies_records_and_notifies():
    copier = FakeCopier(copy_id=777)
    notifier = FakeNotifier()
    service = _service(copier, notifier, user=_User())
    service.feedback_links = FakeLinks()

    ok = asyncio.run(service.submit(42, "student", 100, 55))

    assert ok is True
    assert copier.calls == [(100, 55, 999)]
    assert service.feedback_links.rows == [(777, 42, 55)]
    notice, reply_to = notifier.notices[0]
    assert reply_to == 777
    assert notice.user_id == 42
    assert notice.username == "student"
    assert notice.role == UserRole.TEACHER
    assert notice.groups == (2123,)
    assert notice.teachers == ("Иванов",)


def test_submit_fails_when_copy_fails():
    copier = FakeCopier(copy_id=None)
    notifier = FakeNotifier()
    service = _service(copier, notifier)

    ok = asyncio.run(service.submit(42, "student", 100, 55))

    assert ok is False
    assert service.feedback_links.rows == []
    assert notifier.notices == []


def test_submit_fails_when_notify_fails():
    copier = FakeCopier(copy_id=777)
    notifier = FakeNotifier(fail=True)
    service = _service(copier, notifier)

    ok = asyncio.run(service.submit(42, None, 100, 55))

    assert ok is False


def test_submit_handles_unknown_user():
    copier = FakeCopier(copy_id=777)
    notifier = FakeNotifier()
    service = _service(copier, notifier, user=None)

    ok = asyncio.run(service.submit(42, None, 100, 55))

    assert ok is True
    notice, _ = notifier.notices[0]
    assert notice.role is None
    assert notice.groups == ()
