from dataclasses import dataclass
from datetime import datetime


@dataclass
class ChatMessage:
    id: int
    chat_id: int
    message_id: int
    sent_at: datetime
    from_user_id: int | None
    from_name: str | None
    from_username: str | None
    kind: str
    text: str | None
    file_id: str | None
    file_name: str | None
    file_size: int | None
