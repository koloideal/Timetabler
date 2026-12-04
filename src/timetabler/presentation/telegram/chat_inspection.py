from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from timetabler.application.models import ChatInspection
from timetabler.application.ports import ChatInspector


class TelegramChatInspector(ChatInspector):
    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    async def inspect(self, chat_id: int) -> ChatInspection | None:
        try:
            chat = await self.bot.get_chat(chat_id)
        except TelegramAPIError:
            return None
        return ChatInspection(linked_chat_id=chat.linked_chat_id)
