import asyncio

import httplib2
import pytest
from aiogram.exceptions import TelegramForbiddenError, TelegramMigrateToChat, TelegramRetryAfter
from aiogram.methods import CopyMessage, SendMessage
from googleapiclient.errors import HttpError

from timetabler.application.config import MassBroadcastConfig, SheetsClientConfig
from timetabler.application.exceptions import SheetAccessError
from timetabler.infrastructure.sheets.client import GoogleSheetsClient
from timetabler.presentation.telegram.mass_sender import TelegramMassSender
from timetabler.presentation.telegram.schedule_sender import TelegramScheduleSender


class FakeRequest:
    def __init__(self, outcomes) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def execute(self):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeValues:
    def __init__(self, request: FakeRequest) -> None:
        self.request = request

    def get(self, **kwargs):
        return self.request


class FakeFiles:
    def __init__(self, request: FakeRequest) -> None:
        self.request = request

    def export_media(self, **kwargs):
        return self.request


def sheets_client(**kwargs) -> GoogleSheetsClient:
    return GoogleSheetsClient(
        SheetsClientConfig(
            max_attempts=kwargs.get("max_attempts", 3),
            retry_base_delay=0,
            retry_max_delay=0,
        ),
        "unused.json",
    )


def test_sheets_read_retries_transient_network_errors() -> None:
    async def run() -> None:
        request = FakeRequest([TimeoutError("slow"), {"values": [["ok"]]}])
        client = sheets_client()
        client._values = FakeValues(request)
        assert await client.read_values("sheet", "A1:I2") == [["ok"]]
        assert request.calls == 2

    asyncio.run(run())


def test_sheets_export_uses_same_retry_policy() -> None:
    async def run() -> None:
        request = FakeRequest([ConnectionError("down"), b"xlsx"])
        client = sheets_client()
        client._values = FakeValues(FakeRequest([{"values": []}]))
        client._files = FakeFiles(request)
        assert await client.export_xlsx("sheet") == b"xlsx"
        assert request.calls == 2

    asyncio.run(run())


def test_sheets_does_not_retry_access_denied() -> None:
    async def run() -> None:
        response = httplib2.Response({"status": "403", "reason": "Forbidden"})
        request = FakeRequest([HttpError(response, b"denied")])
        client = sheets_client()
        client._values = FakeValues(request)
        with pytest.raises(SheetAccessError, match="нет доступа"):
            await client.read_values("sheet", "A1")
        assert request.calls == 1

    asyncio.run(run())


def telegram_retry_error(seconds: int=0) -> TelegramRetryAfter:
    return TelegramRetryAfter(SendMessage(chat_id=1, text="x"), "flood", seconds)


def test_telegram_sender_retries_flood_wait() -> None:
    async def run() -> None:
        sender = TelegramScheduleSender(None, None)
        sender._max_retry_wait = 0
        calls = 0

        async def operation():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise telegram_retry_error()
            return "ok"

        assert await sender._retry(operation) == "ok"
        assert calls == 2

    asyncio.run(run())


def test_telegram_sender_stops_after_retry_budget() -> None:
    async def run() -> None:
        sender = TelegramScheduleSender(None, None)
        sender._max_retry_wait = 0
        calls = 0

        async def operation():
            nonlocal calls
            calls += 1
            raise telegram_retry_error()

        with pytest.raises(TelegramRetryAfter):
            await sender._retry(operation)
        assert calls == sender._max_retries

    asyncio.run(run())


def test_telegram_send_text_normalizes_forbidden_to_false() -> None:
    async def run() -> None:
        class Bot:
            async def send_message(self, chat_id, text: str):
                raise TelegramForbiddenError(
                    SendMessage(chat_id=chat_id, text=text), "blocked"
                )

        sender = TelegramScheduleSender(Bot(), None)
        assert await sender.send_text(1, "hello") is False

    asyncio.run(run())



def copy_method(chat_id: int=1) -> CopyMessage:
    return CopyMessage(chat_id=chat_id, from_chat_id=99, message_id=7)


def mass_sender(bot) -> TelegramMassSender:
    return TelegramMassSender(
        bot,
        MassBroadcastConfig(
            send_interval_seconds=0,
            max_retry_attempts=2,
            max_retry_wait_seconds=0,
        ),
    )


def test_mass_sender_retries_flood_wait() -> None:
    async def run() -> None:
        class Bot:
            def __init__(self) -> None:
                self.calls = 0

            async def copy_message(self, chat_id, from_chat_id, message_id):
                self.calls += 1
                if self.calls == 1:
                    raise TelegramRetryAfter(copy_method(chat_id), "flood", 0)

        bot = Bot()
        result = await mass_sender(bot).copy_to(1, 99, [7])
        assert result.value == "ok"
        assert bot.calls == 2

    asyncio.run(run())


def test_mass_sender_follows_chat_migration() -> None:
    async def run() -> None:
        class Bot:
            def __init__(self) -> None:
                self.targets = []

            async def copy_message(self, chat_id, from_chat_id, message_id):
                self.targets.append(chat_id)
                if len(self.targets) == 1:
                    raise TelegramMigrateToChat(copy_method(chat_id), "migrated", 200)

        bot = Bot()
        result = await mass_sender(bot).copy_to(100, 99, [7])
        assert result.value == "ok"
        assert bot.targets == [100, 200]

    asyncio.run(run())


def test_mass_sender_classifies_forbidden_as_blocked() -> None:
    async def run() -> None:
        class Bot:
            async def copy_message(self, chat_id, from_chat_id, message_id):
                raise TelegramForbiddenError(copy_method(chat_id), "blocked")

        result = await mass_sender(Bot()).copy_to(1, 99, [7])
        assert result.value == "blocked"

    asyncio.run(run())
