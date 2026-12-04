from collections.abc import Iterable
from datetime import datetime
from typing import Protocol

from timetabler.application.models import ChatMessage, ScheduledBroadcast


class SettingsRepository(Protocol):
    async def get(self, key: str) -> str | None: ...

    async def set(self, key: str, value: str | None) -> None: ...


class ChatMessageRepository(Protocol):
    async def add(
        self,
        chat_id: int,
        message_id: int,
        sent_at: datetime,
        from_user_id: int | None,
        from_name: str | None,
        from_username: str | None,
        kind: str,
        text: str | None,
        file_id: str | None,
        file_name: str | None,
        file_size: int | None,
    ) -> bool: ...

    async def get_page(self, chat_id: int, offset: int, limit: int) -> list[ChatMessage]: ...

    async def count(self, chat_id: int) -> int: ...

    async def delete_before(self, cutoff: datetime) -> int: ...


class ScheduledBroadcastRepository(Protocol):
    async def create(
        self,
        label: str,
        src_chat_id: int,
        src_message_ids: list[int],
        run_at: datetime,
        user_ids: list[int],
        chat_ids: list[int],
    ) -> int: ...

    async def list_all(self) -> list[ScheduledBroadcast]: ...

    async def delete(self, row_id: int) -> None: ...


class FeedbackLinkRepository(Protocol):
    async def add(
        self, copy_message_id: int, user_id: int, original_message_id: int
    ) -> None: ...

    async def get(self, copy_message_id: int) -> tuple[int, int] | None: ...

    async def delete_before(self, cutoff: datetime) -> int: ...


class KnownTeacherRepository(Protocol):
    async def list_names(self) -> list[str]: ...

    async def touch(self, names: Iterable[str]) -> None: ...
