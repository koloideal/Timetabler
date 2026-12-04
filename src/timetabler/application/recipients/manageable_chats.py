from time import monotonic

from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramAPIError

from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.domain.recipients import GroupChat


async def is_chat_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except TelegramAPIError:
        return False
    return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)


class ManageableChatsService:
    def __init__(self, bot: Bot, cache_ttl: float = 60.0) -> None:
        self._bot = bot
        self._cache_ttl = cache_ttl
        self._cache: dict[int, tuple[list[GroupChat], float]] = {}

    async def manageable_chats(
        self,
        group_chat_service: GroupChatService,
        user_id: int,
        *,
        force: bool = False,
    ) -> list[GroupChat]:
        if not force:
            cached = self._cache.get(user_id)
            if cached is not None and cached[1] > monotonic():
                return cached[0]
        manageable = []
        for chat in await group_chat_service.list_chats():
            try:
                me = await self._bot.get_chat_member(chat.chat_id, self._bot.id)
            except TelegramAPIError:
                continue
            if me.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
                continue
            if await is_chat_admin(self._bot, chat.chat_id, user_id):
                manageable.append(chat)
        self._cache[user_id] = (manageable, monotonic() + self._cache_ttl)
        return manageable
