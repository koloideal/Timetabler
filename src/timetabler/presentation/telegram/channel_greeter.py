import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from timetabler.application.ports.channel_greeter import ChannelGreeter
from timetabler.presentation.messages.notifications import channel_greeting_text


class TelegramChannelGreeter(ChannelGreeter):
    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self._logger = logging.getLogger(__name__)

    async def greet(self, chat_id: int) -> None:
        try:
            await self.bot.send_message(chat_id, channel_greeting_text())
        except TelegramAPIError:
            self._logger.warning("Не удалось отправить приветствие в канал %s", chat_id)
