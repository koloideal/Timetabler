from datetime import datetime

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.application.ports.repositories import GroupChatLookupRepository


class RecordGroupChatMessage:
    def __init__(
        self,
        group_chats: GroupChatLookupRepository,
        chat_log: ChatLogService,
    ) -> None:
        self.group_chats = group_chats
        self.chat_log = chat_log

    async def execute(
        self,
        *,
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
    ) -> bool:
        if await self.group_chats.get_by_id(chat_id) is None:
            return False
        return await self.chat_log.record(
            chat_id=chat_id,
            message_id=message_id,
            sent_at=sent_at,
            from_user_id=from_user_id,
            from_name=from_name,
            from_username=from_username,
            kind=kind,
            text=text,
            file_id=file_id,
            file_name=file_name,
            file_size=file_size,
        )
