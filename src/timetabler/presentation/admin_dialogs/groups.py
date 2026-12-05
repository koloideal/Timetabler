from typing import Any

from aiogram.types import CallbackQuery, Message
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.widgets.input import MessageInput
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

from timetabler.application.config import AppConfig, CreatorConfig
from timetabler.application.ports.repositories import UserRosterRepository
from timetabler.application.recipients.study_group import (
    GroupAliasTooLongError,
    StudyGroupInUseError,
    StudyGroupService,
)
from timetabler.presentation.admin_dialogs.shared import (
    _is_creator,
    _user_button_label,
)
from timetabler.presentation.admin_dialogs.states import AdminPanelSG
from timetabler.presentation.admin_dialogs.users import _user_icons, on_user_selected


@inject
async def get_groups_list_data(
    dialog_manager: DialogManager,
    study_group_service: FromDishka[StudyGroupService],
    **kwargs: Any,
) -> dict[str, Any]:
    groups = await study_group_service.list_groups()
    return {
        "groups": [(str(g.group_id), str(g.group_id)) for g in groups],
        "total_groups": len(groups),
    }


async def on_group_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["selected_group_id"] = int(item_id)
    await manager.switch_to(AdminPanelSG.group_detail)


@inject
async def get_group_detail_data(
    dialog_manager: DialogManager,
    study_group_service: FromDishka[StudyGroupService],
    config: FromDishka[CreatorConfig],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    group_id = dialog_manager.dialog_data.get("selected_group_id")
    if not group_id:
        return {}

    group = await study_group_service.get_by_id(group_id)
    if not group:
        return {}

    return {
        "group_id": group.group_id,
        "alias": group.alias or "—",
        "created_at": group.created_at.strftime("%d.%m.%Y %H:%M"),
        "max_alias": app_config.max_alias_length,
        "is_creator": _is_creator(dialog_manager, config),
    }


@inject
async def get_group_users_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserRosterRepository],
    config: FromDishka[CreatorConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    group_id = dialog_manager.dialog_data.get("selected_group_id")
    if not group_id:
        return {}
    users = await user_service.get_subscribed_to_group(group_id)
    rows = []
    for user in users:
        star = "⭐ " if user.main_group == int(group_id) else ""
        icons = _user_icons(user, config.creator_id)
        rows.append((f"{star}{icons}{_user_button_label(user)}", str(user.user_id)))
    return {
        "group_id": group_id,
        "users": rows,
        "total_users": len(users),
    }


@inject
async def on_edit_group_alias_input(
    message: Message,
    widget: MessageInput,
    manager: DialogManager,
    study_group_service: FromDishka[StudyGroupService],
) -> None:
    group_id = manager.dialog_data.get("selected_group_id")
    if not group_id:
        await manager.switch_to(AdminPanelSG.groups_list)
        return

    alias = (message.text or "").strip()
    try:
        await study_group_service.set_alias(group_id, alias or None)
    except GroupAliasTooLongError as e:
        await message.answer(
            f"❌ Алиас слишком длинный (максимум {e.max_length} символов)"
        )
        return

    await message.answer("✅ Алиас сохранён")
    await manager.switch_to(AdminPanelSG.group_detail)


@inject
async def on_group_alias_clear(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    study_group_service: FromDishka[StudyGroupService],
) -> None:
    group_id = manager.dialog_data.get("selected_group_id")
    if not group_id:
        await manager.switch_to(AdminPanelSG.groups_list)
        return

    await study_group_service.set_alias(group_id, None)
    await call.answer("🗑 Алиас удалён", show_alert=True)
    await manager.switch_to(AdminPanelSG.group_detail)


@inject
async def on_group_delete_confirm(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    study_group_service: FromDishka[StudyGroupService],
) -> None:
    group_id = manager.dialog_data.get("selected_group_id")
    if not group_id:
        await call.answer("❌ Группа не выбрана", show_alert=True)
        return

    try:
        removed = await study_group_service.delete_group(group_id)
    except StudyGroupInUseError as e:
        usage = e.usage
        await call.answer(
            "❌ Группа используется: "
            f"ревизии {usage.revision_entries}, подписки {usage.user_subscriptions}, "
            f"основная у {usage.main_group_users}, чаты {usage.group_chats}",
            show_alert=True,
        )
        return
    await call.answer("🗑 Группа удалена" if removed else "❌ Не удалось удалить", show_alert=True)
    await manager.switch_to(AdminPanelSG.groups_list)

def build_group_windows() -> list[Window]:
    return [
        Window(
            Format("<b>🎓 Группы</b>\n\nВсего: {total_groups}"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="group_select",
                    item_id_getter=lambda x: x[1],
                    items="groups",
                    on_click=on_group_selected,
                ),
                id="groups_scroll",
                width=3,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_groups", state=AdminPanelSG.main),
            state=AdminPanelSG.groups_list,
            getter=get_groups_list_data,
        ),
        Window(
            Format(
                "<b>🎓 Группа {group_id}</b>\n\n"
                "<b>Алиас:</b> {alias}\n"
                "<b>Создана:</b> {created_at}"
            ),
            SwitchTo(Const("👥 Подписчики"), id="group_users", state=AdminPanelSG.group_users),
            SwitchTo(Const("✏️ Изменить алиас"), id="edit_alias", state=AdminPanelSG.group_alias_edit, when="is_creator"),
            SwitchTo(Const("🗑 Удалить группу"), id="del_group", state=AdminPanelSG.group_del_confirm, when="is_creator"),
            SwitchTo(Const("◀️ Назад"), id="back_groups", state=AdminPanelSG.groups_list),
            state=AdminPanelSG.group_detail,
            getter=get_group_detail_data,
        ),
        Window(
            Format("<b>🎓 Группа {group_id}</b>\n\nПодписчиков: {total_users}"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="group_user_select",
                    item_id_getter=lambda x: x[1],
                    items="users",
                    on_click=on_user_selected,
                ),
                id="group_users_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_group_detail_users", state=AdminPanelSG.group_detail),
            state=AdminPanelSG.group_users,
            getter=get_group_users_data,
        ),
        Window(
            Format(
                "<b>🗑 Удаление группы</b>\n\n"
                "Удалить группу {group_id}?\n\n"
                "<blockquote><b>ID:</b> {group_id}\n<b>Алиас:</b> {alias}</blockquote>\n\n"
                "⚠️ <i>Действие необратимо</i>"
            ),
            Row(
                Button(Const("✅ Да, удалить"), id="confirm_del_group", on_click=on_group_delete_confirm),
                SwitchTo(Const("❌ Отмена"), id="back_group_detail", state=AdminPanelSG.group_detail),
            ),
            state=AdminPanelSG.group_del_confirm,
            getter=get_group_detail_data,
        ),
        Window(
            Format(
                "<b>🎓 Группа {group_id}</b>\n\n"
                "<b>Текущий алиас:</b> {alias}\n\n"
                "💬 <b>Введите новый алиас</b>:\n"
                "<i>(максимум {max_alias} символов)</i>"
            ),
            MessageInput(on_edit_group_alias_input, content_types=["text"]),
            Button(Const("🗑 Без алиаса"), id="clear_alias", on_click=on_group_alias_clear),
            SwitchTo(Const("◀️ Назад"), id="back_group_detail_alias", state=AdminPanelSG.group_detail),
            state=AdminPanelSG.group_alias_edit,
            getter=get_group_detail_data,
        ),
    ]
