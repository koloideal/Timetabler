from typing import Protocol

from timetabler.application.models import ChatInspection


class ChatInspector(Protocol):
    async def inspect(self, chat_id: int) -> ChatInspection | None: ...
