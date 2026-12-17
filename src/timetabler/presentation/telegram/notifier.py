import logging
from collections.abc import Sequence
from datetime import date
from time import monotonic

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichBlockUnion,
    InputRichMessage,
    Message,
    ReplyParameters,
)

from timetabler.application.config import CreatorConfig
from timetabler.presentation.messages import channel_approval_buttons
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.application.exceptions import NotificationError
from timetabler.application.models import BroadcastReport, ChannelPendingNotice, FeedbackNotice, NoticeButton, PublishReport, RevisionAnomalyReport
from timetabler.application.ports import ChatDelivery, CreatorNotifier, ScheduleAdminNotifier
from timetabler.domain.revisions import Revision
from timetabler.domain.users import User
from timetabler.presentation.messages import (
    error_text,
    feedback_ban_buttons,
    feedback_header_text,
    new_user_text,
    revision_approval_blocks,
    revision_approval_markup,
    revision_report_blocks,
)
from timetabler.presentation.messages.anomaly_report import anomaly_report_blocks
from timetabler.presentation.messages.notifications import (
    broadcast_report_text,
    channel_send_failed_text,
    hidden_revision_text,
)


class TelegramNotifier(CreatorNotifier, ScheduleAdminNotifier):
    def __init__(self, bot: Bot, config: CreatorConfig, messages_config: MessagesConfig) -> None:
        self.bot = bot
        self.config = config
        self.messages_config = messages_config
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
            scope=BotCommandScopeChat(chat_id=self.config.creator_id),
        )

    async def notify_creator(
        self,
        text: str,
        *,
        buttons: Sequence[Sequence[NoticeButton]] = (),
        reply_to_message_id: int | None = None,
    ) -> None:
        try:
            await self.bot.send_message(
                self.config.creator_id,
                text,
                reply_markup=(
                    InlineKeyboardMarkup(
                        inline_keyboard=[
                            [
                                InlineKeyboardButton(text=b.text, callback_data=b.callback_data)
                                for b in row
                            ]
                            for row in buttons
                        ]
                    )
                    if buttons
                    else None
                ),
                reply_parameters=(
                    ReplyParameters(message_id=reply_to_message_id)
                    if reply_to_message_id
                    else None
                ),
            )
        except TelegramForbiddenError:
            self._logger.warning("Cannot notify creator %s: bot is blocked", self.config.creator_id)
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
        await self.send_rich_message(self.config.creator_id, content, reply_markup)

    async def ask_revision_approval(self, revision: Revision) -> None:
        try:
            await self.send_rich_to_creator(
                revision_approval_blocks(revision, self.messages_config),
                reply_markup=revision_approval_markup(revision.id),
            )
        except TelegramAPIError as e:
            raise NotificationError(str(e)) from e

    async def notify_revision_report(self, report: PublishReport) -> None:
        try:
            await self.send_rich_to_creator(
                revision_report_blocks(report, self.messages_config)
            )
        except TelegramAPIError:
            self._logger.warning(
                "Cannot send revision #%s report to creator", report.revision.id
            )


    async def notify_anomaly_report(
        self, chat_id: int, report: RevisionAnomalyReport
    ) -> ChatDelivery:
        try:
            message = await self.send_rich_message(
                chat_id, anomaly_report_blocks(report, self.messages_config)
            )
            return ChatDelivery(message_id=message.message_id)
        except TelegramForbiddenError as e:
            return ChatDelivery(failed=True, forbidden=True, error=f"forbidden: {e}")
        except TelegramAPIError as e:
            return ChatDelivery(failed=True, error=str(e))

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


    async def notify_hidden_revision(self, for_date: date, marker: str) -> None:
        await self.notify_creator(hidden_revision_text(for_date, marker))

    async def notify_channel_send_failed(self, chat_id: int) -> None:
        await self.notify_creator(channel_send_failed_text(chat_id))

    async def notify_broadcast_report(self, report: BroadcastReport) -> None:
        await self.notify_creator(broadcast_report_text(report))

    async def notify_new_user(self, user: User) -> None:
        await self.notify_creator(new_user_text(user))

    async def notify_channel_pending(self, notice: ChannelPendingNotice) -> None:
        byline = (
            f"\n<b>Добавил:</b> @{notice.added_by}" if notice.added_by else ""
        )
        await self.notify_creator(
            f"<b>📢 Новый канал</b>\n\n"
            f"<b>Название:</b> {notice.title}\n"
            f"<b>ID:</b> <code>{notice.chat_id}</code>{byline}\n\n"
            "Одобрить?",
            buttons=channel_approval_buttons(notice.chat_id),
        )

    async def notify_feedback(
        self, notice: FeedbackNotice, reply_to_message_id: int
    ) -> None:
        await self.notify_creator(
            feedback_header_text(notice),
            buttons=feedback_ban_buttons(notice.user_id),
            reply_to_message_id=reply_to_message_id,
        )
