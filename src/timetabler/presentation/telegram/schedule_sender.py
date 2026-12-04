import asyncio
import logging
import traceback
from collections.abc import Awaitable, Callable
from datetime import date
from typing import TypeVar

from aiogram import Bot
from aiogram.exceptions import (TelegramAPIError, TelegramBadRequest, TelegramForbiddenError,
                                TelegramMigrateToChat, TelegramRetryAfter)
from aiogram.types import (BufferedInputFile, InputRichBlockParagraph, InputRichBlockUnion, InputRichMessage,
                           RichTextItalic)

from timetabler.application.ports import ChatDelivery, ScheduleSender
from timetabler.domain.browse import lessons_for_teacher
from timetabler.domain.revisions import DiffLine
from timetabler.domain.schedule import DaySchedule
from timetabler.infrastructure.config.app import AppConfig
from timetabler.presentation.messages import (channel_blocks, format_browse_schedule, group_content,
                                              note_blocks)
from timetabler.presentation.messages.day_schedule import schedule_notice
from timetabler.presentation.messages.diff import render_diff_line

T = TypeVar("T")

_MAX_RETRIES = 3
_MAX_RETRY_WAIT = 60


def _err_text(e: Exception) -> str:
    tail = "".join(traceback.format_tb(e.__traceback__)[-2:]).strip()
    return f"{type(e).__name__}: {e}\n{tail}" if tail else f"{type(e).__name__}: {e}"


class TelegramScheduleSender(ScheduleSender):
    def __init__(self, bot: Bot, app_config: AppConfig) -> None:
        self.bot = bot
        self.config = app_config
        self._logger = logging.getLogger(__name__)

    async def _retry(self, call: Callable[[], Awaitable[T]]) -> T:
        for attempt in range(_MAX_RETRIES):
            try:
                return await call()
            except TelegramRetryAfter as e:
                if attempt == _MAX_RETRIES - 1:
                    raise
                wait = min(e.retry_after + 1, _MAX_RETRY_WAIT)
                self._logger.warning("Telegram flood control, waiting %ss", wait)
                await asyncio.sleep(wait)
        raise RuntimeError("unreachable")

    @staticmethod
    def _with_diff(
        blocks: list[InputRichBlockUnion], diff_lines: list[DiffLine] | None
    ) -> list[InputRichBlockUnion]:
        if not diff_lines:
            return blocks
        shown = diff_lines[:6]
        rows = []
        for line in shown:
            pos, old, new = render_diff_line(line)
            if old is None:
                rows.append(f"➕ {pos}: {new}")
            elif new is None:
                rows.append(f"➖ {pos}: {old}")
            else:
                rows.append(f"✏️ {pos}: {old} → {new}")
        if len(diff_lines) > len(shown):
            rows.append(f"… и ещё {len(diff_lines) - len(shown)}")
        paragraph = InputRichBlockParagraph(
            text=[RichTextItalic(text="\n".join(rows))]
        )
        return blocks[:1] + [paragraph] + blocks[1:]

    @staticmethod
    def _with_note(
        blocks: list[InputRichBlockUnion], note: str | None, top: bool = False
    ) -> list[InputRichBlockUnion]:
        if not note:
            return blocks
        part = note_blocks(note, top=top)
        return part + blocks if top else blocks + part

    async def send_group_schedule(
        self, chat_id: int, for_date: date, day: DaySchedule, group_id: int,
        note: str | None = None, mode: str = "a", silent: bool = False,
        diff_lines: list[DiffLine] | None = None,
    ) -> ChatDelivery:
        note = note if note is not None else schedule_notice(day, self.config)
        content = group_content(
            day, for_date, group_id, mode, self.config, is_compact=True
        )
        if content is None:
            return ChatDelivery()
        blocks, markup = content
        blocks = self._with_diff(blocks, diff_lines)
        try:
            message = await self._retry(
                lambda: self.bot.send_rich_message(
                    chat_id=chat_id,
                    rich_message=InputRichMessage(blocks=self._with_note(blocks, note)),
                    reply_markup=markup,
                    disable_notification=silent,
                )
            )
            return ChatDelivery(message_id=message.message_id)
        except TelegramForbiddenError as e:
            return ChatDelivery(failed=True, forbidden=True, error=f"forbidden: {e}")
        except TelegramBadRequest as e:
            return ChatDelivery(failed=True, error=f"bad request: {e}")
        except TelegramAPIError as e:
            return ChatDelivery(failed=True, error=_err_text(e))

    async def send_teacher_schedule(
        self, chat_id: int, for_date: date, day: DaySchedule, teacher: str,
        note: str | None = None, silent: bool = False,
    ) -> ChatDelivery:
        note = note if note is not None else schedule_notice(day, self.config)
        lessons = lessons_for_teacher(day, teacher)
        if not lessons:
            return ChatDelivery()
        blocks = format_browse_schedule(
            "teacher", teacher, for_date, lessons, day, self.config
        )
        try:
            message = await self._retry(
                lambda: self.bot.send_rich_message(
                    chat_id=chat_id,
                    rich_message=InputRichMessage(blocks=self._with_note(blocks, note)),
                    disable_notification=silent,
                )
            )
            return ChatDelivery(message_id=message.message_id)
        except TelegramForbiddenError as e:
            return ChatDelivery(failed=True, forbidden=True, error=f"forbidden: {e}")
        except TelegramBadRequest as e:
            return ChatDelivery(failed=True, error=f"bad request: {e}")
        except TelegramAPIError as e:
            return ChatDelivery(failed=True, error=_err_text(e))

    async def send_channel_schedule(
        self, chat_id: int, for_date: date, day: DaySchedule, note: str | None = None
    ) -> int | None:
        note = note if note is not None else schedule_notice(day, self.config)
        if not day.by_group:
            return None
        try:
            message = await self._retry(
                lambda: self.bot.send_rich_message(
                    chat_id=chat_id,
                    rich_message=InputRichMessage(
                        blocks=self._with_note(
                            channel_blocks(day, for_date, self.config, is_compact=True),
                            note, top=True,
                        )
                    ),
                )
            )
            return message.message_id
        except TelegramForbiddenError:
            return None

    async def edit_channel_schedule(
        self, chat_id: int, message_id: int, for_date: date, day: DaySchedule,
        note: str | None = None,
    ) -> bool:
        note = note if note is not None else schedule_notice(day, self.config)
        if not day.by_group:
            return False
        try:
            await self.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                rich_message=InputRichMessage(
                    blocks=self._with_note(
                        channel_blocks(day, for_date, self.config, is_compact=True),
                        note, top=True,
                    )
                ),
            )
            return True
        except TelegramAPIError:
            return False

    async def send_chat_schedule(
        self, chat_id: int, for_date: date, day: DaySchedule, group_id: int,
        note: str | None = None,
    ) -> ChatDelivery:
        note = note if note is not None else schedule_notice(day, self.config)
        content = group_content(
            day, for_date, group_id, "a", self.config, is_compact=True
        )
        if content is None:
            return ChatDelivery()
        blocks, _ = content
        try:
            message = await self._retry(
                lambda: self.bot.send_rich_message(
                    chat_id=chat_id,
                    rich_message=InputRichMessage(blocks=self._with_note(blocks, note)),
                )
            )
            return ChatDelivery(message_id=message.message_id)
        except TelegramMigrateToChat as e:
            return ChatDelivery(migrate_to=e.migrate_to_chat_id)
        except TelegramForbiddenError as e:
            return ChatDelivery(failed=True, forbidden=True, error=f"forbidden: {e}")
        except TelegramBadRequest as e:
            return ChatDelivery(failed=True, error=f"bad request: {e}")
        except TelegramAPIError as e:
            return ChatDelivery(failed=True, error=_err_text(e))

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        try:
            await self._retry(lambda: self.bot.delete_message(chat_id, message_id))
        except TelegramAPIError:
            self._logger.warning("Cannot delete message %s in %s", message_id, chat_id)

    async def pin_chat_message(self, chat_id: int, message_id: int) -> bool:
        try:
            return await self._retry(
                lambda: self.bot.pin_chat_message(
                    chat_id, message_id, disable_notification=True
                )
            )
        except TelegramAPIError:
            return False

    async def unpin_chat_message(self, chat_id: int, message_id: int) -> None:
        try:
            await self.bot.unpin_chat_message(chat_id, message_id=message_id)
        except TelegramAPIError:
            pass

    async def send_text(self, chat_id: int, text: str) -> bool:
        try:
            await self.bot.send_message(chat_id, text)
            return True
        except TelegramAPIError:
            return False

    async def send_document(
        self, chat_id: int, content: bytes, filename: str,
        caption: str | None = None,
    ) -> ChatDelivery:
        try:
            message = await self._retry(
                lambda: self.bot.send_document(
                    chat_id,
                    BufferedInputFile(content, filename=filename),
                    caption=caption,
                )
            )
            return ChatDelivery(message_id=message.message_id)
        except TelegramForbiddenError as e:
            return ChatDelivery(failed=True, forbidden=True, error=f"forbidden: {e}")
        except TelegramAPIError as e:
            return ChatDelivery(failed=True, error=_err_text(e))
