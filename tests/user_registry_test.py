import asyncio
from datetime import UTC, datetime
from typing import cast

from timetabler.application.ports.notifier import CreatorNotifier
from timetabler.application.recipients.user_registry import UserRegistry
from timetabler.application.recipients.user_subscriptions import UserSubscriptionService
from timetabler.domain.users import User, UserRole


def _user(user_id: int = 1) -> User:
    return User(
        user_id=user_id,
        username=None,
        is_banned=False,
        notifications_enabled=True,
        groups=[],
        created_at=datetime.now(UTC),
    )


class FakeUsers:
    def __init__(self) -> None:
        self.users: dict[int, User] = {}

    async def get_by_id(self, user_id: int) -> User | None:
        return self.users.get(user_id)

    async def create(self, user_id: int, username: str | None) -> User | None:
        user = _user(user_id)
        user.username = username
        self.users[user_id] = user
        return user

    async def update_username(self, user_id: int, username: str | None) -> User | None:
        user = self.users.get(user_id)
        if user is not None:
            user.username = username
        return user

    async def update_groups(self, user_id: int, groups: list[int]) -> User | None:
        user = self.users.get(user_id)
        if user is not None:
            user.groups = list(groups)
        return user

    async def set_main_group(self, user_id: int, group_id: int | None) -> User | None:
        user = self.users.get(user_id)
        if user is not None:
            user.main_group = group_id
        return user

    async def set_role(self, user_id: int, role: UserRole) -> User | None:
        user = self.users.get(user_id)
        if user is not None:
            user.role = role
        return user

    async def set_self_teacher(self, user_id: int, teacher: str | None) -> User | None:
        user = self.users.get(user_id)
        if user is not None:
            user.self_teacher = teacher
        return user

    async def set_banned(self, user_id: int, is_banned: bool) -> User | None:
        user = self.users.get(user_id)
        if user is not None:
            user.is_banned = is_banned
        return user

    async def delete(self, user_id: int) -> bool:
        return self.users.pop(user_id, None) is not None

    async def set_subgroup_mode(self, user_id: int, group_id: int, mode) -> User | None:
        return self.users.get(user_id)

    async def update_teachers(self, user_id: int, teachers: list[str]) -> User | None:
        user = self.users.get(user_id)
        if user is not None:
            user.teachers = list(teachers)
        return user


class _FakeUsersExtra:
    pass


class FakeDeliveryStates:
    async def get_state(self, user_id: int) -> None:
        return None

    async def set_bot_blocked(self, user_id: int, blocked: bool) -> None:
        return None


class FakeSubscriptionService:
    async def set_self_teacher(self, user_id: int, teacher: str) -> User | None:
        return None


class FakeNotifier:
    def __init__(self) -> None:
        self.new_users: list[User] = []

    async def notify_new_user(self, user: User) -> None:
        self.new_users.append(user)


def _registry(users: FakeUsers, notifier: FakeNotifier) -> UserRegistry:
    return UserRegistry(
        users, users, users,
        cast(UserSubscriptionService, FakeSubscriptionService()), users,
        FakeDeliveryStates(), cast(CreatorNotifier, notifier),
    )


def test_complete_onboarding_notifies_creator_about_new_user() -> None:
    async def run() -> None:
        users = FakeUsers()
        notifier = FakeNotifier()
        registry = _registry(users, notifier)
        user = await registry.complete_onboarding(
            1, "student", main_group=2124, groups=[2123], role=UserRole.STUDENT
        )
        assert user is not None
        assert len(notifier.new_users) == 1
        assert notifier.new_users[0].user_id == 1
        assert sorted(user.groups) == [2123, 2124]
        assert user.main_group == 2124
        assert user.role == UserRole.STUDENT

    asyncio.run(run())


def test_complete_onboarding_self_teacher_is_set() -> None:
    async def run() -> None:
        users = FakeUsers()
        notifier = FakeNotifier()

        class SelfTeacherService(FakeSubscriptionService):
            def __init__(self) -> None:
                self.calls: list[tuple[int, str]] = []

            async def set_self_teacher(self, user_id: int, teacher: str) -> User | None:
                self.calls.append((user_id, teacher))
                return users.users.get(user_id)

        service = SelfTeacherService()
        registry = UserRegistry(
            users, users, users, cast(UserSubscriptionService, service),
            users, FakeDeliveryStates(), cast(CreatorNotifier, notifier),
        )
        await registry.complete_onboarding(
            1, "teacher", main_group=None, groups=[], self_teacher="Иванов"
        )
        assert service.calls == [(1, "Иванов")]

    asyncio.run(run())
