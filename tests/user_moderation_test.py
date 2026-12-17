import asyncio

from timetabler.application.config import CreatorConfig
from timetabler.application.recipients.user_moderation import UserModerationService


class FakeModeration:
    def __init__(self) -> None:
        self.banned = {}

    async def set_role(self, user_id, role):
        return None

    async def set_banned(self, user_id, is_banned: bool):
        self.banned[user_id] = is_banned
        return _User(user_id, is_banned)

    async def set_schedule_admin(self, user_id, enabled: bool):
        user = _User(user_id)
        user.is_schedule_admin = enabled
        return user


class FakeIdentity:
    async def create(self, user_id, username: str):
        return None

    async def update_username(self, user_id, username: str):
        return None

    async def delete(self, user_id):
        return True


class FakeLookup:
    def __init__(self, user: "_User | None"=None) -> None:
        self.user = user

    async def get_by_id(self, user_id):
        return self.user


class _User:
    def __init__(self, user_id: int=1, is_banned: bool=False) -> None:
        self.user_id = user_id
        self.is_banned = is_banned
        self.is_schedule_admin = False

    def is_effective_schedule_admin(self, creator_id: int) -> bool:
        return self.is_schedule_admin or self.user_id == creator_id


def test_toggle_banned_flips_state() -> None:
    moderation = FakeModeration()
    service = UserModerationService(moderation, FakeIdentity(), FakeLookup(_User(1, is_banned=False)), CreatorConfig(999))

    updated = asyncio.run(service.toggle_banned(1))

    assert updated is not None
    assert updated.is_banned is True
    assert moderation.banned[1] is True


def test_toggle_banned_unbans_banned_user() -> None:
    moderation = FakeModeration()
    service = UserModerationService(moderation, FakeIdentity(), FakeLookup(_User(1, is_banned=True)), CreatorConfig(999))

    updated = asyncio.run(service.toggle_banned(1))

    assert updated is not None
    assert updated.is_banned is False


def test_toggle_banned_returns_none_for_unknown_user() -> None:
    moderation = FakeModeration()
    service = UserModerationService(moderation, FakeIdentity(), FakeLookup(None), CreatorConfig(999))

    updated = asyncio.run(service.toggle_banned(99))

    assert updated is None
    assert moderation.banned == {}


def test_toggle_schedule_admin_assigns_user() -> None:
    moderation = FakeModeration()
    service = UserModerationService(
        moderation, FakeIdentity(), FakeLookup(_User(1)), CreatorConfig(999)
    )

    updated = asyncio.run(service.toggle_schedule_admin(1))

    assert updated is not None
    assert updated.is_schedule_admin is True


def test_creator_cannot_be_demoted_from_schedule_admin() -> None:
    moderation = FakeModeration()
    creator = _User(999)
    service = UserModerationService(
        moderation, FakeIdentity(), FakeLookup(creator), CreatorConfig(999)
    )

    updated = asyncio.run(service.toggle_schedule_admin(999))

    assert updated is creator
    assert creator.is_schedule_admin is False
