import asyncio
from datetime import UTC, datetime
from typing import Any

from aiogram.enums import ChatType
from aiogram.types import Chat, Message, PhotoSize
from aiogram.types import User as TgUser

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.application.models import ChatMessage
from timetabler.presentation.messages.chat_log import render_chat_html
from timetabler.presentation.middlewares.chat_log import message_fields


def _stored(mid: int, day: int = 28, kind: str = "text", text: str | None = "hi",
            from_name: str = "Иван", **kw) -> ChatMessage:
    fields: dict[str, Any] = dict(
        id=mid, chat_id=-100, message_id=mid,
        sent_at=datetime(2026, 11, day, 10, mid % 60, tzinfo=UTC),
        from_user_id=42, from_name=from_name, from_username="ivan",
        kind=kind, text=text, file_id=None, file_name=None, file_size=None,
    )
    fields.update(kw)
    return ChatMessage(**fields)


class _DAO:
    def __init__(self, n: int) -> None:
        self.n = n
        self.last_offset: int | None = None
        self.last_limit: int | None = None

    async def count(self, chat_id: int) -> int:
        return self.n

    async def get_page(self, chat_id: int, offset: int, limit: int):
        self.last_offset, self.last_limit = offset, limit
        return [_stored(i) for i in range(offset, offset + limit)]


def test_page_zero_returns_newest_chunk() -> None:
    dao = _DAO(450)
    messages, total = asyncio.run(ChatLogService(dao).page(-100, 0))
    assert total == 450 and len(messages) == 200
    assert dao.last_offset == 250 and dao.last_limit == 200


def test_older_page_returns_previous_chunk() -> None:
    dao = _DAO(450)
    messages, _ = asyncio.run(ChatLogService(dao).page(-100, 1))
    assert len(messages) == 200
    assert dao.last_offset == 50


def test_oldest_page_is_partial() -> None:
    dao = _DAO(450)
    messages, _ = asyncio.run(ChatLogService(dao).page(-100, 2))
    assert len(messages) == 50
    assert dao.last_offset == 0


def test_page_beyond_total_is_empty() -> None:
    dao = _DAO(50)
    messages, total = asyncio.run(ChatLogService(dao).page(-100, 1))
    assert total == 50 and messages == []


def test_render_html_days_senders_and_media() -> None:
    messages = [
        _stored(1, text="<b>жирный</b>"),
        _stored(2, day=29, kind="photo", text=None, file_size=204800),
        _stored(3, day=29, kind="document", file_name="план.pdf",
               file_size=1048576, from_name="А <Б>"),
    ]
    doc = asyncio.run(
        render_chat_html(None, "Чат", messages, 0, 200, 3, "Europe/Minsk")
    )
    assert "<div class='daysep'>28.11.2026</div>" in doc
    assert "<div class='daysep'>29.11.2026</div>" in doc
    # html_text сохраняет теги отправителя как есть
    assert "<b>жирный</b>" in doc
    assert "@ivan" in doc
    # фото без file_id — только пометка о вложении
    assert "[🖼 Фото · 200 КБ]" in doc
    assert "[📎 Документ · план.pdf · 1.0 МБ]" in doc
    # имя отправителя экранируется
    assert "А &lt;Б&gt;" in doc
    assert "страница 1" in doc and "всего 3" in doc


def test_render_html_empty() -> None:
    doc = asyncio.run(
        render_chat_html(None, "Чат", [], 0, 200, 0, "Europe/Minsk")
    )
    assert "пусто" in doc


def _tg_msg(**kw) -> Message:
    return Message(
        message_id=7,
        date=datetime(2026, 11, 28, 12, 0, tzinfo=UTC),
        chat=Chat(id=-100, type=ChatType.SUPERGROUP),
        **kw,
    )


def test_fields_text_message() -> None:
    m = _tg_msg(
        text="привет",
        from_user=TgUser(id=5, is_bot=False, first_name="Иван"),
    )
    f = message_fields(m)
    assert f["kind"] == "text"
    assert f["text"] == "привет"
    assert f["from_user_id"] == 5
    assert f["from_name"] == "Иван"
    assert f["chat_id"] == -100 and f["message_id"] == 7
    assert f["file_id"] is None


def test_fields_photo_picks_second_largest_size() -> None:
    sizes = [
        PhotoSize(
            file_id=f"p{i}", file_unique_id=f"u{i}",
            width=90 * (i + 1), height=90 * (i + 1), file_size=1000 * (i + 1),
        )
        for i in range(3)
    ]
    m = _tg_msg(photo=sizes, caption="смотри")
    f = message_fields(m)
    assert f["kind"] == "photo"
    assert f["file_id"] == "p1"
    assert f["file_size"] == 2000
    assert f["text"] == "смотри"


def test_fields_sender_chat_fallback() -> None:
    m = _tg_msg(text="пост", sender_chat=Chat(id=-200, type=ChatType.CHANNEL, title="Канал"))
    f = message_fields(m)
    assert f["from_user_id"] is None
    assert f["from_name"] == "Канал"
