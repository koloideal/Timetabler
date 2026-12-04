import base64
import html
import logging
from types import MappingProxyType
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from timetabler.application.models import ChatMessage

_EMBED_MAX_FILE_BYTES = 5 * 1024 * 1024
_EMBED_MAX_TOTAL_BYTES = 20 * 1024 * 1024
_EMBED_MAX_IMAGES = 60

_KIND_LABELS = MappingProxyType({
    "photo": "🖼 Фото",
    "video": "🎥 Видео",
    "document": "📎 Документ",
    "sticker": "🏷 Стикер",
    "voice": "🎤 Голосовое",
    "audio": "🎵 Аудио",
    "video_note": "📹 Кружок",
    "animation": "🎞 GIF",
    "location": "📍 Локация",
    "venue": "📍 Место",
    "contact": "👤 Контакт",
    "poll": "📊 Опрос",
    "dice": "🎲 Дайс",
    "new_chat_members": "➕ Вступил в чат",
    "left_chat_member": "➖ Вышел из чата",
    "new_chat_title": "✏️ Новое название чата",
    "new_chat_photo": "🖼 Новое фото чата",
    "pinned_message": "📌 Закреплено сообщение",
    "migrate_to_chat_id": "↗️ Чат мигрирован в супергруппу",
    "migrate_from_chat_id": "↗️ Чат мигрирован из группы",
    "group_chat_created": "🎉 Чат создан",
})

_EMBEDDABLE_MIME = MappingProxyType({"photo": "image/jpeg", "sticker": "image/webp"})

_logger = logging.getLogger(__name__)


def _fmt_size(size: int | None) -> str:
    if size is None:
        return ""
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} МБ"
    return f"{size // 1024} КБ"


def _sender(msg: ChatMessage) -> str:
    name = html.escape(msg.from_name or "—")
    if msg.from_username:
        return f"{name} <span class='uname'>@{html.escape(msg.from_username)}</span>"
    return name


async def _embed_image(bot: Bot, msg: ChatMessage) -> str | None:
    if msg.file_id is None or msg.kind not in _EMBEDDABLE_MIME:
        return None
    if msg.file_size is not None and msg.file_size > _EMBED_MAX_FILE_BYTES:
        return None
    try:
        tg_file = await bot.get_file(msg.file_id)
        if not tg_file.file_path:
            return None
        buf = await bot.download_file(tg_file.file_path)
    except TelegramAPIError:
        _logger.warning("Cannot download %s for chat log export", msg.file_id)
        return None
    if buf is None:
        return None
    data = buf.read()
    if len(data) > _EMBED_MAX_FILE_BYTES:
        return None
    mime = _EMBEDDABLE_MIME[msg.kind]
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def _media_line(msg: ChatMessage) -> str:
    label = _KIND_LABELS.get(msg.kind, msg.kind)
    parts = [html.escape(label)]
    if msg.file_name:
        parts.append(html.escape(msg.file_name))
    size = _fmt_size(msg.file_size)
    if size:
        parts.append(size)
    return f"<div class='media'>[{' · '.join(parts)}]</div>"


async def render_chat_html(
    bot: Bot,
    title: str,
    messages: list[ChatMessage],
    page: int,
    page_size: int,
    total: int,
    tz_name: str,
) -> str:
    tz = ZoneInfo(tz_name)
    chunks: list[str] = []
    embedded = 0
    embedded_bytes = 0
    last_day = None

    for msg in messages:
        local = msg.sent_at.astimezone(tz)
        if last_day != local.date():
            chunks.append(f"<div class='daysep'>{local.strftime('%d.%m.%Y')}</div>")
            last_day = local.date()

        image_html = ""
        if (
            msg.file_id is not None
            and embedded < _EMBED_MAX_IMAGES
            and embedded_bytes < _EMBED_MAX_TOTAL_BYTES
        ):
            uri = await _embed_image(bot, msg)
            if uri is not None:
                image_html = (
                    f"<img class='att' src='{uri}' "
                    f"alt='{html.escape(msg.file_name or msg.kind)}'>"
                )
                embedded += 1
                embedded_bytes += len(uri)

        body = ""
        if msg.text:
            body += f"<div class='text'>{msg.text}</div>"
        if msg.kind != "text":
            body += _media_line(msg)

        chunks.append(
            "<div class='msg'>"
            f"<div class='meta'>{_sender(msg)}"
            f"<span class='time'>{local.strftime('%H:%M')}</span></div>"
            f"{image_html}{body}"
            "</div>"
        )

    range_note = (
        f"сообщения {total - page * page_size - len(messages) + 1}"
        f"–{total - page * page_size}"
        if messages
        else "пусто"
    )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>{html.escape(title)} — лог чата</title>
<style>
body {{ font-family: -apple-system, 'Segoe UI', Roboto, sans-serif; background: #0e1621; color: #e9edef; max-width: 760px; margin: 0 auto; padding: 16px; }}
h1 {{ font-size: 18px; }} .sub {{ color: #8696a8; font-size: 13px; margin-bottom: 16px; }}
.daysep {{ text-align: center; color: #8696a8; font-size: 12px; margin: 18px 0 8px; }}
.msg {{ background: #182533; border-radius: 10px; padding: 8px 12px; margin: 6px 0; }}
.meta {{ font-size: 13px; color: #4fa3e3; margin-bottom: 2px; }}
.uname {{ color: #8696a8; }} .time {{ float: right; color: #6b7c8d; font-size: 12px; }}
.text {{ white-space: pre-wrap; word-wrap: break-word; }}
.media {{ color: #8696a8; font-size: 13px; font-style: italic; }}
img.att {{ max-width: 100%; max-height: 320px; border-radius: 8px; margin: 4px 0; }}
blockquote {{ border-left: 3px solid #4fa3e3; margin: 4px 0; padding-left: 8px; color: #c4d2dd; }}
</style>
</head>
<body>
<h1>💬 {html.escape(title)}</h1>
<div class="sub">{range_note} · всего {total} · страница {page + 1}</div>
{''.join(chunks)}
</body>
</html>"""
