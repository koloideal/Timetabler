from typing import Any

from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile, CallbackQuery
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.widgets.kbd import (
    Button,
    Row,
    ScrollingGroup,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.application.config import RevisionsConfig
from timetabler.application.recipients.group_chat import GroupChatNotConfigurableError, GroupChatService
from timetabler.domain.recipients import GroupChatStatus
from timetabler.presentation.admin_dialogs.states import AdminPanelSG
from timetabler.presentation.messages.chat_log import render_chat_html


@inject
async def get_chats_list_data(
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    **kwargs: Any,
) -> dict[str, Any]:
    icons = {"not_configured": "⚠️", "active": "🟢", "disabled": "🔴"}
    chats = await group_chat_service.list_chats()
    chats_data = [
        (f"{icons.get(c.status, '❔')} {c.title or c.chat_id}", str(c.chat_id))
        for c in chats
    ]
    return {"chats": chats_data, "total_chats": len(chats)}


async def on_chat_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["selected_chat_id"] = int(item_id)
    await manager.switch_to(AdminPanelSG.chat_detail)


@inject
async def get_chat_detail_data(
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    **kwargs: Any,
) -> dict[str, Any]:
    labels = {"not_configured": "⚠️ Не настроена", "active": "🟢 Включена", "disabled": "🔴 Выключена"}
    chat_id = dialog_manager.dialog_data.get("selected_chat_id")
    if not chat_id:
        return {}

    chat = await group_chat_service.get_by_id(chat_id)
    if not chat:
        return {}

    return {
        "chat_id": chat.chat_id,
        "title": chat.title or "—",
        "status": labels.get(chat.status, chat.status),
        "groups": ", ".join(map(str, chat.study_groups)) or "—",
        "pin": "🟢 вкл" if chat.pin_enabled else "🔴 выкл",
        "added_at": chat.created_at.strftime("%d.%m.%Y %H:%M"),
        "is_active": chat.status == GroupChatStatus.ACTIVE,
        "can_enable": chat.status != GroupChatStatus.ACTIVE and bool(chat.study_groups),
    }


@inject
async def on_chat_toggle(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
) -> None:
    chat_id = manager.dialog_data.get("selected_chat_id")
    if chat_id is None:
        return
    chat = await group_chat_service.get_by_id(chat_id)
    if chat is None:
        await call.answer("❌ Чат не найден", show_alert=True)
        return
    enable = chat.status != GroupChatStatus.ACTIVE
    try:
        await group_chat_service.set_enabled(chat_id, enable)
    except GroupChatNotConfigurableError:
        await call.answer("❌ Сначала выберите группы", show_alert=True)
        return
    await call.answer("🟢 Чат включён" if enable else "🔴 Чат выключен")
    await manager.update({})


async def on_chat_log_open(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    manager.dialog_data["chat_log_page"] = 0
    await manager.switch_to(AdminPanelSG.chat_log)


@inject
async def get_chat_log_data(
    dialog_manager: DialogManager,
    chat_log_service: FromDishka[ChatLogService],
    group_chat_service: FromDishka[GroupChatService],
    **kwargs: Any,
) -> dict[str, Any]:
    chat_id = dialog_manager.dialog_data.get("selected_chat_id")
    page = int(dialog_manager.dialog_data.get("chat_log_page") or 0)
    if not chat_id:
        return {}
    chat = await group_chat_service.get_by_id(chat_id)
    messages, total = await chat_log_service.page(chat_id, page)
    size = ChatLogService.PAGE_SIZE
    return {
        "chat_title": chat.title if chat else str(chat_id),
        "total": total,
        "page": page + 1,
        "has_older": (page + 1) * size < total,
        "has_newer": page > 0,
        "has_messages": bool(messages),
    }


async def on_chat_log_older(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    manager.dialog_data["chat_log_page"] = (
        int(manager.dialog_data.get("chat_log_page") or 0) + 1
    )
    await manager.update({})


async def on_chat_log_newer(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    page = int(manager.dialog_data.get("chat_log_page") or 0)
    manager.dialog_data["chat_log_page"] = max(0, page - 1)
    await manager.update({})


@inject
async def on_chat_log_export(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    chat_log_service: FromDishka[ChatLogService],
    group_chat_service: FromDishka[GroupChatService],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    chat_id = manager.dialog_data.get("selected_chat_id")
    if chat_id is None or call.bot is None:
        return
    page = int(manager.dialog_data.get("chat_log_page") or 0)
    messages, total = await chat_log_service.page(chat_id, page)
    if not messages:
        await call.answer("❌ Нет сообщений", show_alert=True)
        return
    chat = await group_chat_service.get_by_id(chat_id)
    title = (chat.title if chat else None) or str(chat_id)
    await call.answer("⏳ Собираю HTML…")
    html_doc = await render_chat_html(
        call.bot, title, messages, page, ChatLogService.PAGE_SIZE,
        total, revisions_config.update_timezone,
    )
    await call.bot.send_document(
        call.from_user.id,
        BufferedInputFile(
            html_doc.encode("utf-8"),
            filename=f"chat_{chat_id}_page{page + 1}.html",
        ),
        caption=f"📜 <b>{title}</b> — страница {page + 1}, всего сообщений {total}",
    )


@inject
async def on_chat_delete_confirm(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
) -> None:
    chat_id = manager.dialog_data.get("selected_chat_id")
    if chat_id is None:
        await call.answer("❌ Чат не выбран", show_alert=True)
        return
    if call.bot is not None:
        try:
            await call.bot.leave_chat(chat_id)
        except TelegramAPIError:
            pass
    await group_chat_service.remove(chat_id)
    await call.answer("🗑 Чат удалён, я вышел из него", show_alert=True)
    await manager.switch_to(AdminPanelSG.chats_list)

def build_chat_windows() -> list[Window]:
    return [
        Window(
            Format("<b>💬 Чаты</b>\n\nВсего: {total_chats}"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="chat_select",
                    item_id_getter=lambda x: x[1],
                    items="chats",
                    on_click=on_chat_selected,
                ),
                id="chats_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_chats", state=AdminPanelSG.main),
            state=AdminPanelSG.chats_list,
            getter=get_chats_list_data,
        ),
        Window(
            Format(
                "<b>💬 Чат</b>\n\n"
                "<b>Название:</b> {title}\n"
                "<b>ID:</b> {chat_id}\n"
                "<b>Статус:</b> {status}\n"
                "<b>Группы:</b> {groups}\n"
                "<b>Закреп:</b> {pin}\n"
                "<b>Добавлен:</b> {added_at}"
            ),
            Button(Const("🔴 Выключить"), id="chat_disable", on_click=on_chat_toggle, when="is_active"),
            Button(Const("🟢 Включить"), id="chat_enable", on_click=on_chat_toggle, when="can_enable"),
            Row(
                Button(Const("📜 Лог"), id="chat_log_open", on_click=on_chat_log_open),
                SwitchTo(Const("🗑 Удалить"), id="chat_delete", state=AdminPanelSG.chat_del_confirm),
            ),
            SwitchTo(Const("◀️ Назад"), id="back_to_chats", state=AdminPanelSG.chats_list),
            state=AdminPanelSG.chat_detail,
            getter=get_chat_detail_data,
        ),
        Window(
            Format(
                "<b>📜 Лог · {chat_title}</b>\n\n"
                "<b>Всего сообщений:</b> {total}\n"
                "<b>Страница:</b> {page}\n\n"
                "Выберите страницу и нажмите «📤 HTML» — пришлю файл с перепиской."
            ),
            Row(
                Button(Const("⏪ Старее"), id="chat_log_older", on_click=on_chat_log_older, when="has_older"),
                Button(Const("Новее ⏩"), id="chat_log_newer", on_click=on_chat_log_newer, when="has_newer"),
            ),
            Button(Const("📤 HTML"), id="chat_log_export", on_click=on_chat_log_export, when="has_messages"),
            SwitchTo(Const("◀️ Назад"), id="back_chat_detail_log", state=AdminPanelSG.chat_detail),
            state=AdminPanelSG.chat_log,
            getter=get_chat_log_data,
        ),
        Window(
            Format(
                "<b>🗑 Удаление чата</b>\n\n"
                "Удалить чат «{title}» ({chat_id})?\n\n"
                "⚠️ <i>Бот выйдет из чата, расписание туда приходить перестанет.</i>"
            ),
            Row(
                Button(Const("✅ Да, удалить"), id="confirm_del_chat", on_click=on_chat_delete_confirm),
                SwitchTo(Const("❌ Отмена"), id="back_chat_detail_del", state=AdminPanelSG.chat_detail),
            ),
            state=AdminPanelSG.chat_del_confirm,
            getter=get_chat_detail_data,
        ),
    ]
