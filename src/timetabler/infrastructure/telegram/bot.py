from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums.parse_mode import ParseMode

from timetabler.infrastructure.config.models import Config


class KeepaliveAiohttpSession(AiohttpSession):
    def __init__(self) -> None:
        super().__init__()
        self._connector_init["keepalive_timeout"] = 3600


def build_bot(config: Config) -> Bot:
    return Bot(
        token=config.bot.token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=KeepaliveAiohttpSession(),
    )
