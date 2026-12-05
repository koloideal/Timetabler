
import asyncio
from datetime import UTC, datetime

from timetabler.application.recipients.user_subscriptions import UserSubscriptionService
from timetabler.domain.users import User


class _FakeDAO:
    def __init__(self, user: User) -> None:
        self.user = user

    async def get_by_id(self, user_id):
        return self.user

    async def update_groups(self, user_id, groups):
        self.user.groups = groups
        return self.user

    async def set_main_group(self, user_id, group_id):
        self.user.main_group = group_id
        return self.user


def _user(groups: list[int], main: int) -> User:
    return User(
        user_id=1, username=None, is_banned=False, notifications_enabled=True,
        groups=groups, created_at=datetime.now(UTC), main_group=main,
    )


class _FakeDelivery:
    def __init__(self) -> None:
        self.dropped = []

    async def drop_group_messages(self, user_id, group_id) -> None:
        self.dropped.append((user_id, group_id))


def test_switching_main_group_drops_previous_from_subscriptions() -> None:
    async def run() -> None:
        user = _user([2123, 2124], 2123)
        delivery = _FakeDelivery()
        service = UserSubscriptionService(_FakeDAO(user), _FakeDAO(user), delivery)
        await service.set_main_group(1, 2124)
        assert sorted(user.groups) == [2124]
        assert user.main_group == 2124
        assert delivery.dropped == [(1, 2123)]
    asyncio.run(run())


def test_clearing_main_group_drops_it_from_subscriptions() -> None:
    async def run() -> None:
        user = _user([2123, 2124], 2123)
        service = UserSubscriptionService(_FakeDAO(user), _FakeDAO(user), _FakeDelivery())
        await service.set_main_group(1, None)
        assert sorted(user.groups) == [2124]
        assert user.main_group is None
    asyncio.run(run())


def test_same_main_group_keeps_subscriptions() -> None:
    async def run() -> None:
        user = _user([2123, 2124], 2123)
        delivery = _FakeDelivery()
        service = UserSubscriptionService(_FakeDAO(user), _FakeDAO(user), delivery)
        await service.set_main_group(1, 2123)
        assert sorted(user.groups) == [2123, 2124]
        assert delivery.dropped == []
    asyncio.run(run())
