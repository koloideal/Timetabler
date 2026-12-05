from datetime import date

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InputRichMessage, Message
from aiogram_dialog import DialogManager, StartMode
from dishka import FromDishka

from timetabler.application.config import CreatorConfig
from timetabler.application.ports.repositories import UserLookupRepository
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.user_registry import UserRegistry
from timetabler.application.recipients.user_subscriptions import UserSubscriptionService
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.domain.users import SubgroupMode
from timetabler.presentation.messages import (
    group_content,
    group_setup_markup,
    has_home_button,
    parse_teacher_follow_callback,
    subgroup_markup_mode,
    with_home_button,
)
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.presentation.messages.day_schedule import with_schedule_notice
from timetabler.presentation.messages.notifications import creator_help_text, group_help_text, user_help_text
from timetabler.presentation.telegram.chat_membership import is_chat_admin
from timetabler.presentation.user_dialogs import GroupSetupSG, UserMenuSG


def new_user_router() -> Router:
    router = Router()

    @router.message(Command("start"), F.chat.type == "private")
    async def start(
        message: Message,
        dialog_manager: DialogManager,
        user_registry: FromDishka[UserRegistry],
        group_chat_service: FromDishka[GroupChatService],
    ) -> None:
        if message.from_user is None:
            return
        user = await user_registry.sync_username(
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
        config: FromDishka[CreatorConfig],
    ) -> None:
        if message.chat.type != "private":
            await message.answer(group_help_text())
            return
        if message.from_user is None:
            return
        if message.from_user.id == config.creator_id:
            await message.answer(creator_help_text())
        else:
            await message.answer(user_help_text())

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

    @router.callback_query(F.data.startswith("tf:"))
    async def on_teacher_follow_toggle(
        call: CallbackQuery,
        users: FromDishka[UserLookupRepository],
        subscriptions: FromDishka[UserSubscriptionService],
    ) -> None:
        parsed = parse_teacher_follow_callback(call.data or "")
        if parsed is None:
            await call.answer()
            return
        subscribe, teacher = parsed
        user = await users.get_by_id(call.from_user.id)
        subscribed = bool(user and teacher in user.teachers)
        if subscribe and subscribed:
            await call.answer(f"🔔 Вы уже следите за {teacher}")
            return
        if not subscribe and not subscribed:
            await call.answer(f"🔕 Вы не следите за {teacher}")
            return
        updated = await subscriptions.set_teacher_membership(
            call.from_user.id, teacher, subscribe
        )
        if updated is None:
            await call.answer("❌ Сначала откройте меню через /start", show_alert=True)
            return
        if subscribe:
            await call.answer(f"🔔 Подписка на {teacher}")
        else:
            await call.answer(f"🔕 {teacher} убран из подписок")

    @router.callback_query(F.data.startswith("sg:"))
    async def on_subgroup_mode(
        call: CallbackQuery,
        schedule_catalog: FromDishka[ScheduleCatalog],
        subscriptions: FromDishka[UserSubscriptionService],
        messages_config: FromDishka[MessagesConfig],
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

        day = await schedule_catalog.day_schedule(for_date, call.from_user.id)
        content = group_content(
            day, for_date, group_id, selected_mode, messages_config, is_compact=True
        )
        if content is None or not isinstance(call.message, Message):
            await call.answer("❌ Нет расписания за этот день", show_alert=True)
            return
        blocks, markup = content
        blocks = with_schedule_notice(blocks, day, messages_config)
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
        await subscriptions.set_subgroup_mode(call.from_user.id, group_id, selected_mode)
        await call.answer()

    return router
