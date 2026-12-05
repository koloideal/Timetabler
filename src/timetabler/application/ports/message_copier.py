from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class CopyOutcome:
    message_id: int | None
    error: str | None = None


class MessageCopier(Protocol):
    async def copy_message(
        self,
        from_chat_id: int,
        message_id: int,
        to_chat_id: int,
        reply_to_message_id: int | None = None,
    ) -> CopyOutcome: ...
