import asyncio

from aiogram import Bot

from timetabler.application.ports import (
    CreatorNotifier,
    MessageMaintenanceSender,
    RevisionDocumentSender,
    ScheduleSender,
)
from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    RevisionWriteRepository,
)
from timetabler.bootstrap.container import build_container
from timetabler.infrastructure.config.models import BotConfig, Config, GoogleConfig, PostgresConfig
from timetabler.infrastructure.parsing.grid_parser import GridScheduleParser


def test_composition_root_binds_sender_ports_and_leaf_adapters():
    async def run():
        config = Config(
            postgres=PostgresConfig("localhost", 5432, "user", "password", "db"),
            bot=BotConfig("123:test", 1),
            google=GoogleConfig("missing.json"),
        )
        bot = Bot("123:test")
        container = build_container(config, bot)
        try:
            for port in (
                ScheduleSender,
                MessageMaintenanceSender,
                RevisionDocumentSender,
                CreatorNotifier,
                GridScheduleParser,
            ):
                assert await container.get(port) is not None
            async with container() as request:
                assert await request.get(RevisionReadRepository) is not None
                assert await request.get(RevisionWriteRepository) is not None
        finally:
            await container.close()
            await bot.session.close()

    asyncio.run(run())
