
import asyncio
from unittest.mock import Mock

from aiogram.types import Update

from timetabler.presentation.middlewares.serialize_user import SerializeUserMiddleware


def _Update(uid: int) -> Mock:
    update = Mock(spec=Update)
    update.message = Mock()
    update.message.from_user = Mock()
    update.message.from_user.id = uid
    update.callback_query = None
    return update


def test_same_user_updates_are_serialized() -> None:
    asyncio.run(_run_same_user())


async def _run_same_user() -> None:
    mw = SerializeUserMiddleware()
    active = []
    overlap = []

    async def handler(event, data):
        if active:
            overlap.append(True)
        active.append(1)
        await asyncio.sleep(0.01)
        active.pop()
        return None

    update = _Update(42)
    await asyncio.gather(
        mw(handler, update, {}),
        mw(handler, update, {}),
        mw(handler, update, {}),
    )
    assert not overlap


def test_different_users_run_concurrently() -> None:
    asyncio.run(_run_different())


async def _run_different() -> None:
    mw = SerializeUserMiddleware()
    active = []
    overlapped = []

    async def handler(event, data):
        if active:
            overlapped.append(True)
        active.append(1)
        await asyncio.sleep(0.02)
        active.pop()
        return None

    await asyncio.gather(
        mw(handler, _Update(1), {}),
        mw(handler, _Update(2), {}),
    )
    assert overlapped
