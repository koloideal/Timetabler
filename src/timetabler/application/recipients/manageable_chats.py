from time import monotonic

from timetabler.application.ports.chat_membership import ChatMembershipProbe
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.domain.recipients import GroupChat


class ManageableChatsService:
    def __init__(self, membership: ChatMembershipProbe, cache_ttl: float = 60.0) -> None:
        self._membership = membership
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
            if not await self._membership.bot_is_member(chat.chat_id):
                continue
            if await self._membership.is_admin(chat.chat_id, user_id):
                manageable.append(chat)
        self._cache[user_id] = (manageable, monotonic() + self._cache_ttl)
        return manageable
