import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramRetryAfter,
)
from aiogram.types import ReplyParameters

from timetabler.application.config import MassBroadcastConfig
from timetabler.application.ports import MassSender, MessageCopier
from timetabler.application.ports.mass_sender import CopyResult
from timetabler.application.ports.message_copier import CopyOutcome


class TelegramMassSender(MassSender, MessageCopier):
    def __init__(self, bot: Bot, config: MassBroadcastConfig) -> None:
        self.bot = bot
        self.config = config
        self._logger = logging.getLogger(__name__)

    async def copy_message(
        self,
        from_chat_id: int,
        message_id: int,
        to_chat_id: int,
        reply_to_message_id: int | None = None,
    ) -> CopyOutcome:
        try:
            result = await self.bot.copy_message(
                to_chat_id,
                from_chat_id,
                message_id,
                reply_parameters=(
                    ReplyParameters(
                        chat_id=to_chat_id,
                        message_id=reply_to_message_id,
                        allow_sending_without_reply=True,
                    )
                    if reply_to_message_id
                    else None
                ),
            )
            return CopyOutcome(message_id=result.message_id)
        except TelegramAPIError as e:
            self._logger.warning("Copy message %s to %s failed: %s", message_id, to_chat_id, e.message)
            return CopyOutcome(message_id=None, error=e.message)

    async def copy_to(
        self, chat_id: int, from_chat_id: int, message_ids: list[int]
    ) -> CopyResult:
        target = chat_id
        for _ in range(self.config.max_retry_attempts):
            try:
                if len(message_ids) == 1:
                    await self.bot.copy_message(target, from_chat_id, message_ids[0])
                else:
                    await self.bot.copy_messages(target, from_chat_id, message_ids)
                return CopyResult.OK
            except TelegramRetryAfter as e:
                wait = min(e.retry_after + 1, self.config.max_retry_wait_seconds)
                self._logger.warning("Mass broadcast flood control, waiting %ss", wait)
                await asyncio.sleep(wait)
            except TelegramMigrateToChat as e:
                target = e.migrate_to_chat_id
            except TelegramForbiddenError:
                return CopyResult.BLOCKED
            except TelegramBadRequest as e:
                self._logger.warning("Mass copy to %s failed: %s", target, e.message)
                return CopyResult.FAILED
            except TelegramAPIError as e:
                self._logger.warning("Mass copy to %s failed: %s", target, e.message)
                return CopyResult.FAILED
        return CopyResult.FAILED
