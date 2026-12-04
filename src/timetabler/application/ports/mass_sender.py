from enum import StrEnum
from typing import Protocol


class CopyResult(StrEnum):
    OK = "ok"
    BLOCKED = "blocked"
    FAILED = "failed"


class MassSender(Protocol):
    async def copy_to(
        self, chat_id: int, from_chat_id: int, message_ids: list[int]
    ) -> CopyResult: ...
