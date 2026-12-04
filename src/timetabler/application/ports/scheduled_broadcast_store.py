from datetime import datetime
from typing import Protocol

from timetabler.application.models import ScheduledBroadcast


class ScheduledBroadcastStore(Protocol):
    async def create(
        self,
        label: str,
        src_chat_id: int,
        src_message_ids: list[int],
        run_at: datetime,
        user_ids: list[int],
        chat_ids: list[int],
    ) -> int: ...

    async def delete(self, row_id: int) -> None: ...

    async def list_all(self) -> list[ScheduledBroadcast]: ...
