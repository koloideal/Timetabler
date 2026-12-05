from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter, Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyParameters
from aiogram_dialog import DialogManager, StartMode
from dishka import FromDishka

from timetabler.application.administration.feedback import FeedbackService
from timetabler.application.ports.repositories import RevisionReadRepository, UserLookupRepository
from timetabler.application.recipients.channel import ChannelService
from timetabler.application.recipients.user_moderation import UserModerationService
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import RevisionStatus
from timetabler.presentation.admin_dialogs.states import AdminPanelSG
from timetabler.presentation.user_dialogs.feedback import resolve_feedback_target


class FeedbackReplyFilter(BaseFilter):
    async def __call__(self, message: Message) -> bool:
        return message.reply_to_message is not None


def new_admin_router() -> Router:
    router = Router()

    @router.message(Command("admin"))
    async def admin_panel_entry(message: Message, dialog_manager: DialogManager) -> None:
        await dialog_manager.start(AdminPanelSG.main, mode=StartMode.RESET_STACK)

    @router.callback_query(F.data.startswith("rev:approve:"))
    async def on_revision_approve(
        call: CallbackQuery,
        revision_service: FromDishka[RevisionReadRepository],
        publish_revision: FromDishka[PublishRevision],
    ) -> None:
        revision_id = int((call.data or "").rsplit(":", 1)[-1])
        revision = await revision_service.get_by_id(revision_id)
        if revision is None or revision.status != RevisionStatus.PENDING_APPROVAL:
            await call.answer("⚠️ Уже обработано", show_alert=True)
            return

        await publish_revision.execute(revision)

        if isinstance(call.message, Message):
            await call.message.edit_reply_markup(reply_markup=None)
        await call.answer("✅ Опубликовано", show_alert=True)

    @router.callback_query(F.data.startswith("rev:reject:"))
    async def on_revision_reject(
        call: CallbackQuery,
        revision_service: FromDishka[RevisionReadRepository],
        transitions: FromDishka[RevisionTransitions],
    ) -> None:
        revision_id = int((call.data or "").rsplit(":", 1)[-1])
        revision = await revision_service.get_by_id(revision_id)
        if revision is None or revision.status != RevisionStatus.PENDING_APPROVAL:
            await call.answer("⚠️ Уже обработано", show_alert=True)
            return

        await transitions.reject(revision)

        if isinstance(call.message, Message):
            await call.message.edit_reply_markup(reply_markup=None)
        await call.answer("❌ Ревизия отклонена", show_alert=True)

    @router.message(FeedbackReplyFilter(), F.chat.type == "private")
    async def on_feedback_reply(
        message: Message,
        feedback_service: FromDishka[FeedbackService],
    ) -> None:
        if message.reply_to_message is None or message.from_user is None:
            return
        replied = message.reply_to_message
        link = await feedback_service.find_linked_target(
            replied.message_id,
            replied.reply_to_message.message_id if replied.reply_to_message is not None else None,
        )
        target: int | None
        original_id: int | None
        if link is not None:
            target, original_id = link
        else:
            target = resolve_feedback_target(replied)
            original_id = None
        if target is None:
            return
        try:
            await message.copy_to(
                target,
                reply_parameters=(
                    ReplyParameters(chat_id=target, message_id=original_id)
                    if original_id
                    else None
                ),
                allow_sending_without_reply=True,
            )
        except TelegramAPIError as e:
            await message.answer(f"❌ Не доставлено: {e}")
            return
        await message.answer("✅ Ответ отправлен пользователю")

    @router.callback_query(F.data.startswith("fb:ban:"))
    async def on_feedback_ban(
        call: CallbackQuery,
        users: FromDishka[UserLookupRepository],
        moderation: FromDishka[UserModerationService],
    ) -> None:
        user_id = int((call.data or "").rsplit(":", 1)[-1])
        target = await users.get_by_id(user_id)
        if target is None:
            await call.answer("❌ Пользователь не найден", show_alert=True)
            return
        updated = await moderation.set_banned(user_id, not target.is_banned)
        banned = updated.is_banned if updated else not target.is_banned
        if isinstance(call.message, Message):
            label = "🟢 Разбанить" if banned else "🔴 Забанить"
            await call.message.edit_reply_markup(
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text=label, callback_data=f"fb:ban:{user_id}")]
                    ]
                )
            )
        await call.answer(
            "🔴 Заблокирован — не может пользоваться ботом" if banned else "🟢 Разблокирован",
            show_alert=True,
        )

    @router.callback_query(F.data.startswith("chan:approve:"))
    async def on_channel_approve(
        call: CallbackQuery,
        channel_service: FromDishka[ChannelService],
    ) -> None:
        chat_id = int((call.data or "").rsplit(":", 1)[-1])
        channel = await channel_service.approve(chat_id)
        if call.bot is not None:
            try:
                await call.bot.send_message(
                chat_id, "✅ Бот подключён — сюда будет приходить расписание."
                )
            except TelegramAPIError:
                pass
        if isinstance(call.message, Message):
            await call.message.edit_reply_markup(reply_markup=None)
        title = channel.title if channel else chat_id
        await call.answer(f"✅ «{title}» в рассылке", show_alert=True)

    @router.callback_query(F.data.startswith("chan:decline:"))
    async def on_channel_decline(
        call: CallbackQuery,
        channel_service: FromDishka[ChannelService],
    ) -> None:
        chat_id = int((call.data or "").rsplit(":", 1)[-1])
        if call.bot is not None:
            try:
                await call.bot.leave_chat(chat_id)
            except TelegramAPIError:
                pass
        await channel_service.remove(chat_id)
        if isinstance(call.message, Message):
            await call.message.edit_reply_markup(reply_markup=None)
        await call.answer("❌ Канал отклонён, я вышел", show_alert=True)

    return router
