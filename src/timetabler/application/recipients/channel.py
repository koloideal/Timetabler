import logging

from timetabler.application.ports.channel_greeter import ChannelGreeter
from timetabler.application.ports.repositories import ChannelRepository
from timetabler.domain.recipients import Channel, ChannelStatus


class ChannelService:
    def __init__(self, channels_dao: ChannelRepository, greeter: ChannelGreeter) -> None:
        self.channels_dao = channels_dao
        self.greeter = greeter
        self._events = logging.getLogger("events")

    async def register_pending(self, chat_id: int, title: str | None) -> Channel | None:
        channel = await self.channels_dao.upsert_pending(chat_id, title)
        if channel is not None:
            self._events.info("📢 Канал %s (%s) ожидает одобрения", chat_id, title or "—")
        return channel

    async def get_by_id(self, chat_id: int) -> Channel | None:
        return await self.channels_dao.get_by_id(chat_id)

    async def list_channels(self) -> list[Channel]:
        return await self.channels_dao.get_all()

    async def approve(self, chat_id: int) -> Channel | None:
        channel = await self.channels_dao.set_status(chat_id, ChannelStatus.APPROVED)
        if channel is not None:
            self._events.info("✅ Канал %s одобрен", chat_id)
        return channel

    async def approve_pending(self, chat_id: int) -> Channel | None:
        channel = await self.approve(chat_id)
        if channel is not None:
            await self.greeter.greet(chat_id)
        return channel

    async def disable(self, chat_id: int) -> Channel | None:
        channel = await self.channels_dao.set_status(chat_id, ChannelStatus.DISABLED)
        if channel is not None:
            self._events.info("⛔ Канал %s отключён", chat_id)
        return channel

    async def remove(self, chat_id: int) -> bool:
        removed = await self.channels_dao.remove(chat_id)
        if removed:
            self._events.info("🗑 Канал %s удалён", chat_id)
        return removed
