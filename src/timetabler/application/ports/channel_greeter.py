from typing import Protocol


class ChannelGreeter(Protocol):
    async def greet(self, chat_id: int) -> None: ...
