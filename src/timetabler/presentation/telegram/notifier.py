import logging
from time import monotonic

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    InlineKeyboardMarkup,
    InputRichBlockUnion,
    InputRichMessage,
    Message,
    ReplyParameters,
)

from timetabler.application.exceptions import NotificationError
from timetabler.application.models import PublishReport
from timetabler.application.ports import CreatorNotifier
from timetabler.domain.revisions import Revision
from timetabler.domain.users import User
from timetabler.infrastructure.config.app import AppConfig
from timetabler.infrastructure.config.models import Config
from timetabler.presentation.messages import (
    error_text,
    new_user_text,
    revision_approval_blocks,
    revision_approval_markup,
    revision_report_blocks,
)


class TelegramNotifier(CreatorNotifier):
    def __init__(self, bot: Bot, config: Config, app_config: AppConfig) -> None:
        self.bot = bot
        self.config = config
        self.app_config = app_config
        self._logger = logging.getLogger(__name__)
        self._recent_errors: dict[str, float] = {}
        self._error_ttl = 1800

    async def process_set_commands(self) -> None:
        user_commands = [
            BotCommand(command="start", description="Главное меню"),
            BotCommand(command="help", description="Справка"),
        ]

        creator_commands = user_commands + [
            BotCommand(command="admin", description="Админ-панель"),
        ]

        await self.bot.set_my_commands(
            commands=user_commands,
            scope=BotCommandScopeDefault(),
        )

        await self.bot.set_my_commands(
            commands=creator_commands,
            scope=BotCommandScopeChat(chat_id=self.config.bot.creator_id),
        )

    async def notify_creator(
        self,
        text: str,
        reply_markup: InlineKeyboardMarkup | None = None,
        reply_to_message_id: int | None = None,
    ) -> None:
        try:
            await self.bot.send_message(
                self.config.bot.creator_id,
                text,
                reply_markup=reply_markup,
                reply_parameters=(
                    ReplyParameters(message_id=reply_to_message_id)
                    if reply_to_message_id
                    else None
                ),
            )
        except TelegramForbiddenError:
            self._logger.warning("Cannot notify creator %s: bot is blocked", self.config.bot.creator_id)
        except TelegramAPIError as e:
            raise NotificationError(str(e)) from e

    async def send_rich_message(
        self,
        chat_id: int,
        content: str | list[InputRichBlockUnion],
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> Message:
        rich_message = (
            InputRichMessage(markdown=content)
            if isinstance(content, str)
            else InputRichMessage(blocks=content)
        )
        return await self.bot.send_rich_message(
            chat_id=chat_id,
            rich_message=rich_message,
            reply_markup=reply_markup,
        )

    async def send_rich_to_creator(
        self,
        content: str | list[InputRichBlockUnion],
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> None:
        await self.send_rich_message(self.config.bot.creator_id, content, reply_markup)

    async def ask_revision_approval(self, revision: Revision) -> None:
        try:
            await self.send_rich_to_creator(
                revision_approval_blocks(revision, self.app_config),
                reply_markup=revision_approval_markup(revision.id),
            )
        except TelegramAPIError as e:
            raise NotificationError(str(e)) from e

    async def notify_revision_report(self, report: PublishReport) -> None:
        try:
            await self.send_rich_to_creator(
                revision_report_blocks(report, self.app_config)
            )
        except TelegramAPIError:
            self._logger.warning(
                "Cannot send revision #%s report to creator", report.revision.id
            )

    async def notify_error(self, title: str, details: str = "") -> None:
        text = error_text(title, details)
        now = monotonic()
        self._recent_errors = {
            t: at for t, at in self._recent_errors.items() if now - at < self._error_ttl
        }
        if text in self._recent_errors:
            return
        self._recent_errors[text] = now
        try:
            await self.notify_creator(text)
        except NotificationError:
            self._logger.warning("Cannot send error notice to creator")

    async def notify_new_user(self, user: User) -> None:
        await self.notify_creator(new_user_text(user))
