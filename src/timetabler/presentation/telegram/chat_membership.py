from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramAPIError

from timetabler.application.ports.chat_membership import ChatMembershipProbe


async def is_chat_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except TelegramAPIError:
        return False
    return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)


class TelegramChatMembershipProbe(ChatMembershipProbe):
    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    async def is_admin(self, chat_id: int, user_id: int) -> bool:
        return await is_chat_admin(self.bot, chat_id, user_id)

    async def bot_is_member(self, chat_id: int) -> bool:
        try:
            member = await self.bot.get_chat_member(chat_id, self.bot.id)
        except TelegramAPIError:
            return False
        return member.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED)
