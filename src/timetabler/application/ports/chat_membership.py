from typing import Protocol


class ChatMembershipProbe(Protocol):
    async def is_admin(self, chat_id: int, user_id: int) -> bool: ...

    async def bot_is_member(self, chat_id: int) -> bool: ...
