from aiogram import Bot
from dishka import AsyncContainer, make_async_container

from timetabler.infrastructure.config.models import Config
from timetabler.infrastructure.ioc import (
    AppConfigProvider,
    DatabaseProvider,
    ParsersProvider,
    PresentationProvider,
    ServicesProvider,
    SheetsProvider,
)


def build_container(config: Config, bot: Bot) -> AsyncContainer:
    return make_async_container(
        DatabaseProvider(), ServicesProvider(), SheetsProvider(), ParsersProvider(),
        PresentationProvider(), AppConfigProvider(), context={Config: config, Bot: bot},
    )
