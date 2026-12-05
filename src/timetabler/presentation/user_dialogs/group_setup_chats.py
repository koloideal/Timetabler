from typing import Any

from aiogram import Bot, F
from aiogram.types import CallbackQuery, User
from aiogram_dialog import DialogManager, StartMode, Window
from aiogram_dialog.widgets.kbd import Button, Column, Select
from aiogram_dialog.widgets.text import Const, Format
from aiogram_dialog.widgets.widget_event import SimpleEventProcessor
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.manageable_chats import ManageableChatsService
from timetabler.presentation.telegram.chat_membership import is_chat_admin
from timetabler.presentation.user_dialogs.group_setup_shared import _chat_label
from timetabler.presentation.user_dialogs.states import GroupSetupSG, UserMenuSG


@inject
async def get_chats_list_data(
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    chats_service: FromDishka[ManageableChatsService],
    **kwargs: Any,
) -> dict[str, Any]:
    user = dialog_manager.middleware_data.get("event_from_user")
    if not isinstance(user, User):
        return {"chats": [], "has_chats": False}

    chats = await chats_service.manageable_chats(group_chat_service, user.id)
    return {
        "chats": [(str(c.chat_id), _chat_label(c)) for c in chats],
        "has_chats": bool(chats),
    }

@inject
async def on_chat_selected(
    callback: CallbackQuery,
    widget: Select[str],
    dialog_manager: DialogManager,
    item_id: str,
    group_chat_service: FromDishka[GroupChatService],
) -> None:
    chat = await group_chat_service.get_by_id(int(item_id))
    if chat is None:
        await callback.answer("❌ Чат не найден", show_alert=True)
        return
    bot = callback.bot
    if bot is None or callback.from_user is None or not await is_chat_admin(
        bot, chat.chat_id, callback.from_user.id
    ):
        await callback.answer("❌ Нужны права администратора чата", show_alert=True)
        return
    dialog_manager.dialog_data["chat_id"] = chat.chat_id
    await dialog_manager.switch_to(
        GroupSetupSG.settings if chat.study_groups else GroupSetupSG.pick_groups
    )

@inject
async def get_add_chat_data(
    dialog_manager: DialogManager,
    **kwargs: Any,
) -> dict[str, Any]:
    bot = dialog_manager.middleware_data.get("bot")
    username = "меня"
    if isinstance(bot, Bot):
        me = await bot.get_me()
        if me.username:
            username = f"@{me.username}"
    return {"bot_username": username}

async def on_back_to_menu(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
) -> None:
    await dialog_manager.start(UserMenuSG.main, mode=StartMode.RESET_STACK)

@inject
async def on_settings_back(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    chats_service: FromDishka[ManageableChatsService],
) -> None:
    chats = await chats_service.manageable_chats(
        group_chat_service, callback.from_user.id, force=True
    )
    if len(chats) <= 1:
        await on_back_to_menu(callback, widget, dialog_manager)
    else:
        await dialog_manager.switch_to(GroupSetupSG.chats_list)

@inject
async def on_add_chat(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    chats_service: FromDishka[ManageableChatsService],
) -> None:
    chats = await chats_service.manageable_chats(
        group_chat_service, callback.from_user.id, force=True
    )
    dialog_manager.dialog_data["add_chat_prev"] = [c.chat_id for c in chats]
    await dialog_manager.switch_to(GroupSetupSG.add_chat)

@inject
async def on_add_chat_refresh(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    chats_service: FromDishka[ManageableChatsService],
    ) -> None:
    chats = await chats_service.manageable_chats(
        group_chat_service, callback.from_user.id, force=True
    )
    prev = set(dialog_manager.dialog_data.get("add_chat_prev", ()))
    new = [c for c in chats if c.chat_id not in prev]
    if not new:
        await callback.answer(
            "Чат пока не появился — проверьте, что я добавлен в группу "
            "и вы её администратор",
            show_alert=True,
        )
        return
    dialog_manager.dialog_data.pop("add_chat_prev", None)
    chat = new[0]
    dialog_manager.dialog_data["chat_id"] = chat.chat_id
    await callback.answer(f"✅ Найден чат «{chat.title or chat.chat_id}»")
    await dialog_manager.switch_to(
        GroupSetupSG.settings if chat.study_groups else GroupSetupSG.pick_groups
    )

@inject
async def on_add_chat_back(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    chats_service: FromDishka[ManageableChatsService],
) -> None:
    chats = await chats_service.manageable_chats(
        group_chat_service, callback.from_user.id, force=True
    )
    if len(chats) == 1:
        chat = chats[0]
        dialog_manager.dialog_data["chat_id"] = chat.chat_id
        await dialog_manager.switch_to(
            GroupSetupSG.settings if chat.study_groups else GroupSetupSG.pick_groups
        )
        return
    await dialog_manager.switch_to(GroupSetupSG.chats_list)


def build_chat_list_windows() -> list[Window]:
    return [
        Window(
            Const(
                "<b>💬 Мои чаты</b>\n\n"
                "Нет чатов. Добавьте меня в группу и нажмите «➕ Добавить чат».",
                when=~F["has_chats"],
            ),
            Const(
                "<b>💬 Мои чаты</b>\n\n"
                "Выберите чат для настройки:",
                when=F["has_chats"],
            ),
            Column(
                Select[str](
                    Format("{item[1]}"),
                    id="chat_sel",
                    item_id_getter=lambda item: item[0],
                    items="chats",
                    on_click=SimpleEventProcessor(on_chat_selected),
                ),
                when=F["has_chats"],
            ),
            Button(Const("➕ Добавить чат"), id="add_chat_list", on_click=on_add_chat),
            Button(Const("◀️ В главное меню"), id="to_menu", on_click=on_back_to_menu),
            state=GroupSetupSG.chats_list,
            getter=get_chats_list_data,
        ),
    ]


def build_add_chat_windows() -> list[Window]:
    return [
        Window(
            Format(
                "<b>➕ Добавить чат</b>\n\n"
                "1. Добавьте {bot_username} в групповой чат.\n"
                "2. Вернитесь сюда и нажмите «🔄 Обновить».\n\n"
                "<i>Чат появится, если вы — его администратор.</i>"
            ),
            Button(Const("🔄 Обновить"), id="add_chat_refresh", on_click=on_add_chat_refresh),
            Button(Const("◀️ Назад"), id="add_chat_back", on_click=on_add_chat_back),
            state=GroupSetupSG.add_chat,
            getter=get_add_chat_data,
        ),
    ]
