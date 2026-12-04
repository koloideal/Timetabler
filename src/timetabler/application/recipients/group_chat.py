import logging

from timetabler.application.ports.repositories import GroupChatRepository
from timetabler.domain.recipients import GroupChat, GroupChatStatus


class GroupChatNotConfigurableError(ValueError):
    pass


class GroupChatService:
    def __init__(self, group_chats_dao: GroupChatRepository) -> None:
        self.group_chats_dao = group_chats_dao
        self._events = logging.getLogger("events")

    async def register(self, chat_id: int, title: str | None, added_by_user_id: int | None) -> GroupChat | None:
        chat = await self.group_chats_dao.upsert(chat_id, title, added_by_user_id)
        if chat is not None:
            self._events.info("➕ Бот добавлен в чат %s (%s)", chat_id, title or "—")
        return chat

    async def mark_removed(self, chat_id: int) -> GroupChat | None:
        chat = await self.group_chats_dao.set_status(chat_id, GroupChatStatus.DISABLED)
        if chat is not None:
            self._events.info("➖ Бот удалён из чата %s", chat_id)
        return chat

    async def remove(self, chat_id: int) -> bool:
        return await self.group_chats_dao.remove(chat_id)

    async def get_by_id(self, chat_id: int) -> GroupChat | None:
        return await self.group_chats_dao.get_by_id(chat_id)

    async def list_chats(self) -> list[GroupChat]:
        return await self.group_chats_dao.get_all()

    async def get_pending_for_user(self, user_id: int) -> list[GroupChat]:
        return await self.group_chats_dao.get_pending_for_user(user_id)

    async def select_groups(
        self, chat_id: int, study_groups: list[int], configured_by_user_id: int
    ) -> GroupChat | None:
        if not study_groups:
            raise GroupChatNotConfigurableError("chat needs at least one study group")
        chat = await self.group_chats_dao.set_study_groups(chat_id, study_groups, configured_by_user_id)
        if chat is not None:
            self._events.info(
                "🎓 Чат %s настроен на группы %s", chat_id, ",".join(map(str, study_groups))
            )
        return chat

    async def set_enabled(self, chat_id: int, enabled: bool) -> GroupChat | None:
        if enabled:
            chat = await self.group_chats_dao.get_by_id(chat_id)
            if chat is None:
                return None
            if not chat.study_groups:
                raise GroupChatNotConfigurableError("chat has no study groups")
        status = GroupChatStatus.ACTIVE if enabled else GroupChatStatus.DISABLED
        chat = await self.group_chats_dao.set_status(chat_id, status)
        if chat is not None:
            marker = "✅" if enabled else "⛔"
            state = "включена" if enabled else "выключена"
            self._events.info("%s Рассылка в чат %s %s", marker, chat_id, state)
        return chat

    async def set_pin(self, chat_id: int, enabled: bool) -> GroupChat | None:
        return await self.group_chats_dao.set_pin_enabled(chat_id, enabled)

    async def set_pinned_messages(self, chat_id: int, message_ids: list[int]) -> GroupChat | None:
        return await self.group_chats_dao.set_pinned_messages(chat_id, message_ids)
