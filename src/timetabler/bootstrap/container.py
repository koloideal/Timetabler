from aiogram import Bot
from dishka import AsyncContainer, make_async_container

from timetabler.bootstrap.providers import (
    AppConfigProvider,
    DatabaseProvider,
    ParsersProvider,
    PresentationProvider,
    ServicesProvider,
    SheetsProvider,
)
from timetabler.infrastructure.config.models import Config


def build_container(config: Config, bot: Bot) -> AsyncContainer:
    return make_async_container(
        DatabaseProvider(), ServicesProvider(), SheetsProvider(), ParsersProvider(),
        PresentationProvider(), AppConfigProvider(), context={Config: config, Bot: bot},
    )
