
import asyncio
from datetime import UTC, datetime

from timetabler.application.recipients.user import UserService
from timetabler.domain.users import User


class _FakeDAO:
    def __init__(self, user):
        self.user = user

    async def get_by_id(self, user_id):
        return self.user

    async def update_groups(self, user_id, groups):
        self.user.groups = groups
        return self.user

    async def set_main_group(self, user_id, group_id):
        self.user.main_group = group_id
        return self.user


class _FakeDeliveryStates:
    async def get_state(self, user_id):
        return None

    async def set_bot_blocked(self, user_id, blocked):
        pass


def _user(groups, main):
    return User(
        user_id=1, username=None, is_banned=False, notifications_enabled=True,
        groups=groups, created_at=datetime.now(UTC), main_group=main,
    )


def test_switching_main_group_drops_previous_from_subscriptions():
    async def run():
        user = _user([2123, 2124], 2123)
        service = UserService(
            _FakeDAO(user), _FakeDAO(user), _FakeDAO(user), _FakeDAO(user),
            _FakeDAO(user), _FakeDAO(user), _FakeDAO(user), _FakeDeliveryStates(),
        )
        await service.set_main_group(1, 2124)
        assert sorted(user.groups) == [2124]
        assert user.main_group == 2124
    asyncio.run(run())


def test_clearing_main_group_drops_it_from_subscriptions():
    async def run():
        user = _user([2123, 2124], 2123)
        service = UserService(
            _FakeDAO(user), _FakeDAO(user), _FakeDAO(user), _FakeDAO(user),
            _FakeDAO(user), _FakeDAO(user), _FakeDAO(user), _FakeDeliveryStates(),
        )
        await service.set_main_group(1, None)
        assert sorted(user.groups) == [2124]
        assert user.main_group is None
    asyncio.run(run())


def test_same_main_group_keeps_subscriptions():
    async def run():
        user = _user([2123, 2124], 2123)
        service = UserService(
            _FakeDAO(user), _FakeDAO(user), _FakeDAO(user), _FakeDAO(user),
            _FakeDAO(user), _FakeDAO(user), _FakeDAO(user), _FakeDeliveryStates(),
        )
        await service.set_main_group(1, 2123)
        assert sorted(user.groups) == [2123, 2124]
    asyncio.run(run())
