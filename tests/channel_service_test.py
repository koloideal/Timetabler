import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

from timetabler.application.models import ChannelPendingNotice
from timetabler.application.recipients.channel import ChannelService
from timetabler.domain.recipients import Channel, ChannelStatus


def _channel(chat_id: int, status: ChannelStatus = ChannelStatus.PENDING) -> Channel:
    return Channel(
        chat_id=chat_id,
        title="Тестовый",
        status=status,
        created_at=datetime.now(UTC),
    )


class FakeChannelRepository:
    def __init__(self, channel: Channel | None = None) -> None:
        self.channel = channel
        self.statuses: list[tuple[int, ChannelStatus]] = []

    async def upsert_pending(self, chat_id: int, title: str | None) -> Channel | None:
        self.channel = _channel(chat_id)
        return self.channel

    async def set_status(self, chat_id: int, status: ChannelStatus) -> Channel | None:
        self.statuses.append((chat_id, status))
        if self.channel is None:
            return None
        self.channel = _channel(chat_id, status)
        return self.channel

    async def get_by_id(self, chat_id: int) -> Channel | None:
        return self.channel

    async def get_all(self) -> list[Channel]:
        return [self.channel] if self.channel else []

    async def remove(self, chat_id: int) -> bool:
        return self.channel is not None


class FakeGreeter:
    def __init__(self) -> None:
        self.greeted: list[int] = []

    async def greet(self, chat_id: int) -> None:
        self.greeted.append(chat_id)


class FakeNotifier:
    def __init__(self) -> None:
        self.pending: list[ChannelPendingNotice] = []
        self.new_users: list[object] = []

    async def notify_channel_pending(self, notice: ChannelPendingNotice) -> None:
        self.pending.append(notice)


def _service(
    repo: FakeChannelRepository, greeter: FakeGreeter, notifier: FakeNotifier
) -> ChannelService:
    return ChannelService(repo, greeter, notifier)  # type: ignore[arg-type]


def test_approve_pending_greets_channel_after_approval() -> None:
    async def run() -> None:
        repo = FakeChannelRepository(_channel(-100))
        greeter = FakeGreeter()
        service = _service(repo, greeter, FakeNotifier())
        channel = await service.approve_pending(-100)
        assert channel is not None
        assert channel.status == ChannelStatus.APPROVED
        assert greeter.greeted == [-100]
        assert (-100, ChannelStatus.APPROVED) in repo.statuses

    asyncio.run(run())


def test_approve_pending_skips_greeting_when_channel_missing() -> None:
    async def run() -> None:
        repo = FakeChannelRepository(None)
        greeter = FakeGreeter()
        service = _service(repo, greeter, FakeNotifier())
        channel = await service.approve_pending(-100)
        assert channel is None
        assert greeter.greeted == []

    asyncio.run(run())


def test_plain_approve_does_not_greet() -> None:
    async def run() -> None:
        repo = FakeChannelRepository(_channel(-100))
        greeter = FakeGreeter()
        service = _service(repo, greeter, FakeNotifier())
        await service.approve(-100)
        assert greeter.greeted == []

    asyncio.run(run())


def test_register_pending_notifies_creator_with_structured_notice() -> None:
    async def run() -> None:
        notifier = FakeNotifier()
        service = _service(FakeChannelRepository(), FakeGreeter(), notifier)
        channel = await service.register_pending(-100, "Канал группы", added_by="admin")
        assert channel is not None
        assert len(notifier.pending) == 1
        notice = notifier.pending[0]
        assert notice.chat_id == -100
        assert notice.title == "Канал группы"
        assert notice.added_by == "admin"

    asyncio.run(run())


def test_register_pending_falls_back_to_id_when_title_missing() -> None:
    async def run() -> None:
        notifier = FakeNotifier()
        service = _service(FakeChannelRepository(), FakeGreeter(), notifier)
        await service.register_pending(-100, None)
        assert notifier.pending[0].title == str(-100)
        assert notifier.pending[0].added_by is None

    asyncio.run(run())
