from dataclasses import dataclass


@dataclass(frozen=True)
class ChatInspection:
    linked_chat_id: int | None
