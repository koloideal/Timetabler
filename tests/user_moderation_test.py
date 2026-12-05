import asyncio

from timetabler.application.recipients.user_moderation import UserModerationService


class FakeModeration:
    def __init__(self) -> None:
        self.banned = {}

    async def set_role(self, user_id, role):
        return None

    async def set_banned(self, user_id, is_banned: bool):
        self.banned[user_id] = is_banned
        return _User(user_id, is_banned)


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


def test_toggle_banned_flips_state() -> None:
    moderation = FakeModeration()
    service = UserModerationService(moderation, FakeIdentity(), FakeLookup(_User(1, is_banned=False)))

    updated = asyncio.run(service.toggle_banned(1))

    assert updated is not None
    assert updated.is_banned is True
    assert moderation.banned[1] is True


def test_toggle_banned_unbans_banned_user() -> None:
    moderation = FakeModeration()
    service = UserModerationService(moderation, FakeIdentity(), FakeLookup(_User(1, is_banned=True)))

    updated = asyncio.run(service.toggle_banned(1))

    assert updated is not None
    assert updated.is_banned is False


def test_toggle_banned_returns_none_for_unknown_user() -> None:
    moderation = FakeModeration()
    service = UserModerationService(moderation, FakeIdentity(), FakeLookup(None))

    updated = asyncio.run(service.toggle_banned(99))

    assert updated is None
    assert moderation.banned == {}
