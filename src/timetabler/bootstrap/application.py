import asyncio
import os
from logging import getLogger

from dishka.integrations.aiogram import setup_dishka

from timetabler.application.scheduling.poller import SheetsPoller
from timetabler.bootstrap.container import build_container
from timetabler.bootstrap.startup import run_startup
from timetabler.infrastructure.config import load_config
from timetabler.infrastructure.logging.logger import setup_logging
from timetabler.infrastructure.telegram.bot import build_bot
from timetabler.presentation.registry import build_dispatcher


async def run_application() -> None:
    os.makedirs('logs', exist_ok=True)
    setup_logging('secret_data/logger-config.json')
    logger = getLogger('main')
    config = load_config('secret_data/config.toml')
    bot = build_bot(config)
    container = build_container(config, bot)
    dp = build_dispatcher()
    setup_dishka(router=dp, container=container, auto_inject=True)
    await run_startup(container, bot, logger)
    poller = SheetsPoller(container)
    poll_task = asyncio.create_task(poller.run())
    logger.critical('Starting Timetabler...')
    try:
        await dp.start_polling(bot)
    finally:
        poll_task.cancel()
        await asyncio.gather(poll_task, return_exceptions=True)
        await container.close()
        await bot.session.close()
