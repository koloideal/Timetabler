import asyncio
from collections.abc import Awaitable, Callable
from logging import Logger
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError
from dishka import AsyncContainer

from timetabler.application.exceptions import StorageError
from timetabler.application.mass_broadcast.service import MassBroadcastService
from timetabler.application.recipients.prune_dead_chats import PruneDeadChats
from timetabler.presentation.telegram import TelegramNotifier


async def startup_call(logger: Logger, label: str, call: Callable[[], Awaitable[Any]], attempts: int = 6, delay: float = 2.0) -> None:
    for attempt in range(1, attempts + 1):
        try:
            await call()
            return
        except TelegramNetworkError as e:
            if attempt == attempts:
                break
            logger.warning('%s failed: %s — retry in %.0fs (%d/%d)', label, e, delay, attempt, attempts)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)
    logger.warning('%s skipped after %d attempts — continuing startup', label, attempts)


async def run_startup(container: AsyncContainer, bot: Bot, logger: Logger) -> None:
    async with container() as scope:
        notifier = await scope.get(TelegramNotifier)
        await startup_call(logger, 'set_my_commands', notifier.process_set_commands)
        try:
            await (await scope.get(PruneDeadChats)).execute()
        except StorageError:
            logger.exception('Dead chats prune failed — continuing startup')
        try:
            await (await scope.get(MassBroadcastService)).restore()
        except OSError:
            logger.exception('Scheduled broadcasts restore failed — continuing startup')
    await startup_call(logger, 'delete_webhook', lambda: bot.delete_webhook(drop_pending_updates=True))
