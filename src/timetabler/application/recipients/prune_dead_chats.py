import logging

from timetabler.application.ports import ChatInspector
from timetabler.application.recipients.group_chat import GroupChatService


class PruneDeadChats:
    def __init__(self, group_chats: GroupChatService, inspector: ChatInspector) -> None:
        self.group_chats = group_chats
        self.inspector = inspector
        self._logger = logging.getLogger(__name__)

    async def execute(self) -> int:
        pruned = 0
        for chat in await self.group_chats.list_chats():
            inspection = await self.inspector.inspect(chat.chat_id)
            if inspection is None:
                reason = "unreachable"
            elif inspection.linked_chat_id is not None:
                reason = "linked discussion"
            else:
                continue
            await self.group_chats.remove(chat.chat_id)
            pruned += 1
            self._logger.info(
                "Pruned %s chat %s (%s)", reason, chat.chat_id, chat.title
            )
        return pruned
