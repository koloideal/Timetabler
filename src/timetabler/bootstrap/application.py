import asyncio
from logging import getLogger

from dishka.integrations.aiogram import setup_dishka

from timetabler.application.config import CreatorConfig
from timetabler.bootstrap.container import build_container
from timetabler.bootstrap.scheduler import SheetsPollingRunner
from timetabler.bootstrap.startup import run_startup
from timetabler.infrastructure.config import load_config
from timetabler.infrastructure.logging.logger import setup_logging
from timetabler.presentation.telegram.bot import build_bot
from timetabler.presentation.registry import build_dispatcher


async def run_application() -> None:
    setup_logging('secret_data/logger-config.json')
    logger = getLogger('main')
    events = getLogger('events')
    config = load_config('secret_data/config.toml')
    bot = build_bot(config.bot.token)
    container = build_container(config, bot)
    creator_config = await container.get(CreatorConfig)
    dp = build_dispatcher(container, creator_config)
    setup_dishka(router=dp, container=container, auto_inject=True)
    await run_startup(container, bot, logger)
    poller = SheetsPollingRunner(container)
    poll_task = asyncio.create_task(poller.run())
    events.info('🚀 Timetabler запускается')
    try:
        await dp.start_polling(bot)
    finally:
        poll_task.cancel()
        await asyncio.gather(poll_task, return_exceptions=True)
        await container.close()
        await bot.session.close()
        events.info('🛑 Timetabler остановлен')
