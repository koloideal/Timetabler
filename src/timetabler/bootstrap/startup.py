import asyncio
from collections.abc import Awaitable, Callable
from logging import Logger
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError
from dishka import AsyncContainer
from sqlalchemy.exc import SQLAlchemyError

from timetabler.application.mass_broadcast.service import MassBroadcastService
from timetabler.application.recipients.group_chat import GroupChatService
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


async def prune_dead_chats(bot: Bot, service: GroupChatService, logger: Logger) -> None:
    for chat in await service.list_chats():
        try:
            full = await bot.get_chat(chat.chat_id)
        except TelegramAPIError:
            await service.remove(chat.chat_id)
            logger.info('Pruned unreachable chat %s (%s)', chat.chat_id, chat.title)
            continue
        if full.linked_chat_id is not None:
            await service.remove(chat.chat_id)
            logger.info('Pruned linked discussion %s (%s)', chat.chat_id, chat.title)


async def run_startup(container: AsyncContainer, bot: Bot, logger: Logger) -> None:
    async with container() as scope:
        notifier = await scope.get(TelegramNotifier)
        await startup_call(logger, 'set_my_commands', notifier.process_set_commands)
        try:
            await prune_dead_chats(bot, await scope.get(GroupChatService), logger)
        except (TelegramAPIError, SQLAlchemyError):
            logger.exception('Dead chats prune failed — continuing startup')
        try:
            await (await scope.get(MassBroadcastService)).restore()
        except OSError:
            logger.exception('Scheduled broadcasts restore failed — continuing startup')
    await startup_call(logger, 'delete_webhook', lambda: bot.delete_webhook(drop_pending_updates=True))
