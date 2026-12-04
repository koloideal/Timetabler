from datetime import date

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InputRichMessage, Message
from aiogram_dialog import DialogManager, StartMode
from dishka import FromDishka

from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.manageable_chats import is_chat_admin
from timetabler.application.recipients.user import UserService
from timetabler.application.scheduling.publishing.broadcast import BroadcastService
from timetabler.domain.users import SubgroupMode
from timetabler.infrastructure.config.app import AppConfig
from timetabler.infrastructure.config.models import Config
from timetabler.presentation.messages import (
    group_content,
    group_setup_markup,
    has_home_button,
    subgroup_markup_mode,
    with_home_button,
)
from timetabler.presentation.messages.day_schedule import with_schedule_notice
from timetabler.presentation.user_dialogs import GroupSetupSG, UserMenuSG


def new_user_router() -> Router:
    router = Router()

    @router.message(Command("start"), F.chat.type == "private")
    async def start(
        message: Message,
        dialog_manager: DialogManager,
        user_service: FromDishka[UserService],
        group_chat_service: FromDishka[GroupChatService],
    ) -> None:
        if message.from_user is None:
            return
        user = await user_service.get_by_id(message.from_user.id)
        if (
            user is not None
            and message.from_user.username is not None
            and user.username != message.from_user.username
        ):
            user = await user_service.update_username(
                message.from_user.id, message.from_user.username
            )
        await dialog_manager.start(
            UserMenuSG.role_pick if user is None else UserMenuSG.main,
            mode=StartMode.RESET_STACK,
            data={"onboarding": True} if user is None else None,
        )

        for chat in await group_chat_service.get_pending_for_user(message.from_user.id):
            await message.answer(
                f"👋 Вы добавили меня в «{chat.title or chat.chat_id}».\n\n"
                "Настроить расписание сейчас?",
                reply_markup=group_setup_markup(chat.chat_id),
            )

    @router.message(Command("help"), F.chat.type.in_({"private", "group", "supergroup"}))
    async def help_handler(
        message: Message,
        config: FromDishka[Config],
        app_config: FromDishka[AppConfig],
    ) -> None:
        if message.chat.type != "private":
            await message.answer(app_config.group_help)
            return
        if message.from_user is None:
            return
        if message.from_user.id == config.bot.creator_id:
            await message.answer(app_config.creator_help)
        else:
            await message.answer(app_config.user_help)

    @router.callback_query(F.data.startswith("gchat:setup:"))
    async def on_group_setup_invite(
        call: CallbackQuery,
        dialog_manager: DialogManager,
        bot: FromDishka[Bot],
        group_chat_service: FromDishka[GroupChatService],
    ) -> None:
        chat_id = int((call.data or "").rsplit(":", 1)[-1])
        chat = await group_chat_service.get_by_id(chat_id)
        if chat is None or not await is_chat_admin(bot, chat_id, call.from_user.id):
            await call.answer("❌ Вы не админ этого чата", show_alert=True)
            return
        state = GroupSetupSG.settings if chat.study_groups else GroupSetupSG.pick_groups
        await dialog_manager.start(state, data={"chat_id": chat_id}, mode=StartMode.RESET_STACK)
        await call.answer()

    @router.callback_query(F.data == "gchat:later")
    async def on_group_setup_later(call: CallbackQuery) -> None:
        if isinstance(call.message, Message):
            await call.message.edit_reply_markup(reply_markup=None)
        await call.answer("Хорошо — потом настроите в «💬 Мои чаты»")

    @router.callback_query(F.data == "view:home")
    async def on_view_home(
        call: CallbackQuery, dialog_manager: DialogManager
    ) -> None:
        await dialog_manager.start(UserMenuSG.main, mode=StartMode.RESET_STACK)
        await call.answer()

    @router.callback_query(F.data.startswith("sg:"))
    async def on_subgroup_mode(
        call: CallbackQuery,
        broadcast_service: FromDishka[BroadcastService],
        user_service: FromDishka[UserService],
        app_config: FromDishka[AppConfig],
    ) -> None:
        try:
            _, gid_s, date_s, mode = (call.data or "").split(":")
            group_id = int(gid_s)
            for_date = date(int(date_s[:4]), int(date_s[4:6]), int(date_s[6:8]))
        except (ValueError, AttributeError):
            await call.answer()
            return
        try:
            selected_mode = SubgroupMode(mode)
        except ValueError:
            await call.answer()
            return

        current = subgroup_markup_mode(
            call.message.reply_markup if isinstance(call.message, Message) else None
        )
        if mode == current:
            await call.answer()
            return

        day = await broadcast_service.day_schedule(for_date, call.from_user.id)
        content = group_content(
            day, for_date, group_id, selected_mode, app_config, is_compact=True
        )
        if content is None or not isinstance(call.message, Message):
            await call.answer("❌ Нет расписания за этот день", show_alert=True)
            return
        blocks, markup = content
        blocks = with_schedule_notice(blocks, day, app_config)
        if has_home_button(
            call.message.reply_markup if isinstance(call.message, Message) else None
        ):
            markup = with_home_button(markup)
        try:
            await call.message.edit_text(
                rich_message=InputRichMessage(blocks=blocks),
                reply_markup=markup,
            )
        except TelegramBadRequest as e:
            if "not modified" not in e.message.lower() and call.bot is not None:
                try:
                    await call.message.edit_reply_markup(reply_markup=None)
                except TelegramAPIError:
                    pass
                await call.bot.send_rich_message(
                    chat_id=call.message.chat.id,
                    rich_message=InputRichMessage(blocks=blocks),
                    reply_markup=markup,
                )
        await user_service.set_subgroup_mode(call.from_user.id, group_id, selected_mode)
        await call.answer()

    return router
