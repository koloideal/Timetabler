from typing import Any

from aiogram import F
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, ChatMemberAdministrator, ChatMemberOwner, User
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.widgets.kbd import Button, Column, Row, SwitchTo
from aiogram_dialog.widgets.text import Const, Format
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.config import RevisionsConfig
from timetabler.application.models import GroupChatDeliveryResult
from timetabler.application.recipients.group_chat import GroupChatNotConfigurableError, GroupChatService
from timetabler.application.recipients.manageable_chats import ManageableChatsService
from timetabler.application.scheduling.poller import next_study_day, schedule_today
from timetabler.application.scheduling.publishing.deliver_group_chat import DeliverGroupChat
from timetabler.domain.recipients import GroupChatStatus
from timetabler.presentation.telegram.chat_membership import is_chat_admin
from timetabler.presentation.user_dialogs.group_setup_chats import on_add_chat, on_settings_back
from timetabler.presentation.user_dialogs.group_setup_shared import _current_chat
from timetabler.presentation.user_dialogs.states import GroupSetupSG


@inject
async def get_settings_data(
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    chats_service: FromDishka[ManageableChatsService],
    **kwargs: Any,
) -> dict[str, Any]:
    labels = {"not_configured": "⚠️ Не настроена", "active": "🟢 Включена", "disabled": "🔴 Выключена"}
    chat = await _current_chat(dialog_manager, group_chat_service)
    user = dialog_manager.middleware_data.get("event_from_user")
    single_chat = False
    if isinstance(user, User):
        single_chat = len(await chats_service.manageable_chats(group_chat_service, user.id)) == 1
    if chat is None:
        return {
            "title": "—", "groups": "—", "status": "—", "pin": "—",
            "pin_toggle": "—", "active_toggle": "—", "configured": False,
            "single_chat": single_chat,
        }
    return {
        "title": chat.title or str(chat.chat_id),
        "groups": ", ".join(str(g) for g in chat.study_groups) or "—",
        "status": labels.get(chat.status, chat.status),
        "pin": "🟢 вкл" if chat.pin_enabled else "🔴 выкл",
        "pin_toggle": "📌 Выключить закреп" if chat.pin_enabled else "📌 Включить закреп",
        "active_toggle": "🔴 Отключить рассылку" if chat.status == GroupChatStatus.ACTIVE else "🟢 Включить рассылку",
        "configured": bool(chat.study_groups),
        "single_chat": single_chat,
    }

@inject
async def get_pin_denied_data(
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    **kwargs: Any,
) -> dict[str, Any]:
    chat = await _current_chat(dialog_manager, group_chat_service)
    return {"title": (chat.title or str(chat.chat_id)) if chat else "—"}

@inject
async def on_toggle_pin(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
) -> None:
    chat = await _current_chat(dialog_manager, group_chat_service)
    bot = callback.bot
    if chat is None or bot is None or callback.from_user is None:
        await callback.answer("❌ Чат не найден", show_alert=True)
        return
    if not await is_chat_admin(bot, chat.chat_id, callback.from_user.id):
        await callback.answer("❌ Нужны права администратора чата", show_alert=True)
        return

    if chat.pin_enabled:
        for mid in chat.pinned_message_ids:
            try:
                await bot.unpin_chat_message(chat.chat_id, message_id=mid)
            except TelegramAPIError:
                pass
        await group_chat_service.set_pinned_messages(chat.chat_id, [])
        await group_chat_service.set_pin(chat.chat_id, False)
        return

    can_pin = False
    try:
        me = await bot.get_chat_member(chat.chat_id, bot.id)
        can_pin = isinstance(me, ChatMemberOwner) or (
            isinstance(me, ChatMemberAdministrator)
            and bool(me.can_pin_messages)
        )
    except TelegramAPIError:
        pass
    if not can_pin:
        await dialog_manager.switch_to(GroupSetupSG.pin_denied)
        return
    await group_chat_service.set_pin(chat.chat_id, True)

@inject
async def on_send_test(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    deliver_group_chat: FromDishka[DeliverGroupChat],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    chat = await _current_chat(dialog_manager, group_chat_service)
    bot = callback.bot
    if chat is None or bot is None or callback.from_user is None:
        await callback.answer("❌ Чат не найден", show_alert=True)
        return
    if not await is_chat_admin(bot, chat.chat_id, callback.from_user.id):
        await callback.answer("❌ Нужны права администратора чата", show_alert=True)
        return
    result = await deliver_group_chat.execute(
        chat, next_study_day(schedule_today(revisions_config.update_timezone))
    )
    text = {
        GroupChatDeliveryResult.SENT: "✅ Отправлено",
        GroupChatDeliveryResult.EMPTY: "❌ Нет расписания для выбранных групп",
        GroupChatDeliveryResult.FAILED: "❌ Не удалось отправить",
    }.get(result, result)
    await callback.answer(text, show_alert=True)

@inject
async def on_toggle_active(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
) -> None:
    chat = await _current_chat(dialog_manager, group_chat_service)
    bot = callback.bot
    if chat is None or bot is None or callback.from_user is None:
        await callback.answer("❌ Чат не найден", show_alert=True)
        return
    if not await is_chat_admin(bot, chat.chat_id, callback.from_user.id):
        await callback.answer("❌ Нужны права администратора чата", show_alert=True)
        return
    enabled = chat.status != GroupChatStatus.ACTIVE
    try:
        await group_chat_service.set_enabled(chat.chat_id, enabled)
    except GroupChatNotConfigurableError:
        await callback.answer("❌ Сначала выберите группы", show_alert=True)
        return
    await callback.answer(
        "🟢 Рассылка включена" if enabled else "🔴 Рассылка выключена"
    )


def build_group_settings_windows() -> list[Window]:
    return [
        Window(
            Format(
                "<b>💬 {title}</b>\n\n"
                "<b>Группы:</b> {groups}\n"
                "<b>Рассылка:</b> {status}\n"
                "<b>Закреп:</b> {pin}"
            ),
            Column(
                SwitchTo(Const("✏️ Изменить группы"), id="change_groups", state=GroupSetupSG.pick_groups, when=F["configured"]),
                Button(Format("{pin_toggle}"), id="pin_toggle", on_click=on_toggle_pin, when=F["configured"]),
                Button(Const("📤 Тестовая отправка"), id="send_test", on_click=on_send_test, when=F["configured"]),
                Button(Format("{active_toggle}"), id="active_toggle", on_click=on_toggle_active, when=F["configured"]),
            ),
            Button(Const("◀️ Назад"), id="back_chats", on_click=on_settings_back),
            Button(
                Const("➕ Добавить чат"),
                id="add_chat_settings",
                on_click=on_add_chat,
                when=F["single_chat"],
            ),
            state=GroupSetupSG.settings,
            getter=get_settings_data,
        ),
        Window(
            Format(
                "<b>📌 Закреп недоступен</b>\n\n"
                "Выдайте мне права администратора с правом «Закрепление сообщений» "
                "в «{title}» и проверьте снова."
            ),
            Row(
                Button(Const("🔄 Проверить снова"), id="pin_check", on_click=on_toggle_pin),
                SwitchTo(Const("◀️ Назад"), id="back_settings2", state=GroupSetupSG.settings),
            ),
            state=GroupSetupSG.pin_denied,
            getter=get_pin_denied_data,
        ),
    ]
