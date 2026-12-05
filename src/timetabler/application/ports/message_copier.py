from typing import Protocol


class MessageCopier(Protocol):
    async def copy_message(
        self, from_chat_id: int, message_id: int, to_chat_id: int
    ) -> int | None: ...
