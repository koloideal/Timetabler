from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramAPIError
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

from timetabler.application.config import RevisionsConfig, CreatorConfig
from timetabler.application.models import UserAccount
from timetabler.application.recipients.user_directory import UserDirectory
from timetabler.application.recipients.user_moderation import UserModerationService
from timetabler.application.scheduling.browse import fuzzy_match
from timetabler.domain.users import User, UserRole
from timetabler.presentation.admin_dialogs.shared import (
    _format_groups,
    _format_teachers,
    _user_button_label,
)
from timetabler.presentation.admin_dialogs.states import AdminPanelSG


def _user_icons(user: User, creator_id: int, bot_blocked: bool = False) -> str:
    if user.user_id == creator_id:
        return "👑 "
    icons = ""
    if user.is_effective_schedule_admin(creator_id):
        icons += "🛡"
    if user.is_banned:
        icons += "🔴"
    if bot_blocked:
        icons += "🚫"
    if not user.notifications_enabled:
        icons += "🔕"
    return f"{icons} " if icons else ""


def _user_rows(users: list[User], creator_id: int) -> list[tuple[str, str]]:
    return [
        (f"{_user_icons(u, creator_id)}{_user_button_label(u)}", str(u.user_id))
        for u in users
    ]


def _account_rows(accounts: list[UserAccount], creator_id: int) -> list[tuple[str, str]]:
    return [
        (
            f"{_user_icons(account.user, creator_id, account.delivery.bot_blocked)}"
            f"{_user_button_label(account.user)}",
            str(account.user.user_id),
        )
        for account in accounts
    ]


def _user_sorts() -> tuple[tuple[str, str], ...]:
    return (
        ("active", "🕐 по активности"),
        ("reg", "📅 по регистрации"),
        ("groups", "🎓 по кол-ву групп"),
        ("clicks", "🖱 по нажатиям"),
        ("name", "🔤 по имени"),
    )


def _user_filters() -> tuple[tuple[str, str], ...]:
    return (
        ("all", "👥 все"),
        ("student", "🎓 студенты"),
        ("teacher", "👨‍🏫 преподаватели"),
        ("schedule_admin", "🛡 админы расписания"),
        ("muted", "🔕 без звука"),
        ("banned", "🔴 забанены"),
        ("blocked", "🚫 заблокировали бота"),
    )


def _user_filter_match(account: UserAccount, flt: str, creator_id: int) -> bool:
    user = account.user
    if flt == "student":
        return user.role == UserRole.STUDENT
    if flt == "teacher":
        return user.role == UserRole.TEACHER
    if flt == "schedule_admin":
        return user.is_effective_schedule_admin(creator_id)
    if flt == "muted":
        return not user.notifications_enabled
    if flt == "banned":
        return user.is_banned
    if flt == "blocked":
        return account.delivery.bot_blocked
    return True


def _cycle_option(
    key: str, options: Sequence[tuple[str, str]]
) -> Callable[[CallbackQuery, Button, DialogManager], Awaitable[None]]:
    async def handler(
        call: CallbackQuery, button: Button, manager: DialogManager
    ) -> None:
        ids = [o[0] for o in options]
        current = manager.dialog_data.get(key)
        manager.dialog_data[key] = (
            ids[(ids.index(current) + 1) % len(ids)]
            if current in ids
            else ids[0]
        )
        await call.answer()
    return handler


@inject
async def get_users_list_data(
    dialog_manager: DialogManager,
    user_directory: FromDishka[UserDirectory],
    config: FromDishka[CreatorConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    query = (dialog_manager.dialog_data.get("user_query") or "").lower()
    sort = str(dialog_manager.dialog_data.get("users_sort") or "active")
    flt = str(dialog_manager.dialog_data.get("users_filter") or "all")
    accounts = await user_directory.list_accounts()
    total = len(accounts)
    if flt != "all":
        accounts = [a for a in accounts if _user_filter_match(a, flt, config.creator_id)]
    filtered = len(accounts)
    if query:
        matched_names = set(
            fuzzy_match(query, [a.user.username for a in accounts if a.user.username])
        )
        accounts = [
            a for a in accounts
            if (a.user.username in matched_names) or query in str(a.user.user_id)
        ]
    epoch = datetime(1970, 1, 1, tzinfo=ZoneInfo("UTC"))
    if sort == "reg":
        accounts.sort(key=lambda a: a.user.created_at or epoch, reverse=True)
    elif sort == "groups":
        accounts.sort(
            key=lambda a: len(a.user.groups) + (1 if a.user.main_group else 0),
            reverse=True,
        )
    elif sort == "clicks":
        accounts.sort(
            key=lambda a: (a.activity.button_clicks, a.activity.start_count), reverse=True
        )
    elif sort == "name":
        accounts.sort(key=lambda a: (a.user.username or "я").lower())
    else:
        accounts.sort(
            key=lambda a: a.activity.last_seen_at or a.user.created_at or epoch,
            reverse=True,
        )
    return {
        "users": _account_rows(accounts, config.creator_id),
        "total_users": len(accounts),
        "all_users": total,
        "has_query": bool(query),
        "query": query,
        "sort_btn": f"⇅ Сортировка: {dict(_user_sorts()).get(sort, sort)}",
        "filter_btn": (
            f"🗂 Фильтр: {dict(_user_filters()).get(flt, flt)} "
            f"({filtered} из {total})"
        ),
    }


@inject
async def on_user_search_input(
    message: Message,
    widget: MessageInput,
    manager: DialogManager,
) -> None:
    query = (message.text or "").strip().lstrip("@")
    manager.dialog_data["user_query"] = query or None


async def on_user_search_reset(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    manager.dialog_data.pop("user_query", None)
    await manager.update({})


async def on_user_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    back_keys = {
        AdminPanelSG.group_users.state: "group_users",
        AdminPanelSG.schedule_admins.state: "schedule_admins",
    }
    current = (
        manager.current_context().state.state if manager.has_context() else ""
    )
    manager.dialog_data["user_detail_back"] = back_keys.get(current, "users_list")
    manager.dialog_data["selected_user_id"] = int(item_id)
    await manager.switch_to(AdminPanelSG.user_detail)


@inject
async def get_user_detail_data(
    dialog_manager: DialogManager,
    user_directory: FromDishka[UserDirectory],
    config: FromDishka[CreatorConfig],
    revisions_config: FromDishka[RevisionsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    user_id = dialog_manager.dialog_data.get("selected_user_id")
    if not user_id:
        return {}

    account = await user_directory.get_account(user_id)
    if account is None:
        return {}

    user = account.user
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    is_self = bool(event_from_user and event_from_user.id == user.user_id)
    target_is_creator = user.user_id == config.creator_id

    can_ban = not is_self and not target_is_creator

    role = (
        "преподаватель" if user.role == UserRole.TEACHER
        else "учащийся" if user.role == UserRole.STUDENT
        else "—"
    )
    if user.self_teacher:
        role += f" ({user.self_teacher})"
    tz = ZoneInfo(revisions_config.update_timezone)
    ban_status = "🔴 Заблокирован" if user.is_banned else "🟢 Активен"
    if account.delivery.bot_blocked:
        ban_status += " · 🚫 заблокировал бота"
    return {
        "user_id": user.user_id,
        "username": f"@{user.username}" if user.username else "—",
        "registered_at": user.created_at.strftime("%d.%m.%Y %H:%M"),
        "last_seen": (
            account.activity.last_seen_at.astimezone(tz).strftime("%d.%m.%Y %H:%M")
            if account.activity.last_seen_at
            else "—"
        ),
        "notify_status": (
            "🔔 включены" if user.notifications_enabled else "🔕 без звука"
        ),
        "button_clicks": account.activity.button_clicks,
        "start_count": account.activity.start_count,
        "groups": _format_groups(user.groups),
        "role": role,
        "teachers": _format_teachers(user.teachers),
        "ban_status": ban_status,
        "ban_button_text": "🟢 Разблокировать" if user.is_banned else "🔴 Заблокировать",
        "can_ban": can_ban,
        "can_delete": not target_is_creator,
        "can_toggle_admin": not target_is_creator,
        "schedule_admin_status": (
            "✅ да" if user.is_effective_schedule_admin(config.creator_id) else "—"
        ),
        "admin_button_text": (
            "🛡 Админ расписания: ✅"
            if user.is_effective_schedule_admin(config.creator_id)
            else "🛡 Админ расписания: ❌"
        ),
    }


@inject
async def on_ban_toggle(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    moderation: FromDishka[UserModerationService],
    config: FromDishka[CreatorConfig],
) -> None:
    user_id = manager.dialog_data.get("selected_user_id")
    if not user_id or user_id == config.creator_id or user_id == call.from_user.id:
        await call.answer("❌ Нельзя заблокировать этого пользователя", show_alert=True)
        return

    updated = await moderation.toggle_banned(user_id)
    if updated:
        await call.answer(
            "🟢 Пользователь разблокирован" if not updated.is_banned else "🔴 Пользователь заблокирован",
            show_alert=True,
        )
    else:
        await call.answer("❌ Не удалось обновить", show_alert=True)


@inject
async def on_schedule_admin_toggle(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    moderation: FromDishka[UserModerationService],
    config: FromDishka[CreatorConfig],
) -> None:
    user_id = manager.dialog_data.get("selected_user_id")
    if not user_id:
        await call.answer("❌ Пользователь не найден", show_alert=True)
        return
    if user_id == config.creator_id:
        await call.answer("👑 Creator всегда админ расписания", show_alert=True)
        return
    updated = await moderation.toggle_schedule_admin(user_id)
    if updated:
        await call.answer(
            "🛡 Админ расписания назначен"
            if updated.is_effective_schedule_admin(config.creator_id)
            else "🛡 Админ расписания снят"
        )
    else:
        await call.answer("❌ Не удалось обновить", show_alert=True)


@inject
async def get_schedule_admins_data(
    dialog_manager: DialogManager,
    user_directory: FromDishka[UserDirectory],
    config: FromDishka[CreatorConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    accounts = await user_directory.list_accounts()
    admins = [
        account.user for account in accounts
        if account.user.is_effective_schedule_admin(config.creator_id)
    ]
    admins.sort(key=lambda u: (u.user_id != config.creator_id, (u.username or "").lower(), u.user_id))
    return {
        "users": _user_rows(admins, config.creator_id),
        "total": len(admins),
        "has_recipients": bool(admins),
    }


@inject
async def on_user_message_input(
    message: Message,
    widget: MessageInput,
    manager: DialogManager,
) -> None:
    user_id = manager.dialog_data.get("selected_user_id")
    if user_id is None:
        await manager.switch_to(AdminPanelSG.users_list)
        return
    try:
        await message.copy_to(int(user_id))
    except TelegramAPIError as e:
        await message.answer(f"❌ Не доставлено: {type(e).__name__}")
        await manager.switch_to(AdminPanelSG.user_detail)
        return
    await message.answer("✅ Сообщение отправлено")
    await manager.switch_to(AdminPanelSG.user_detail)


async def on_detail_back(call: CallbackQuery, button: Button, manager: DialogManager) -> None:
    targets = {
        "delivery_error_detail": AdminPanelSG.delivery_error_detail,
        "group_users": AdminPanelSG.group_users,
        "users_list": AdminPanelSG.users_list,
        "schedule_admins": AdminPanelSG.schedule_admins,
    }
    await manager.switch_to(
        targets.get(manager.dialog_data.get("user_detail_back") or "", AdminPanelSG.users_list)
    )


@inject
async def on_user_delete(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    moderation: FromDishka[UserModerationService],
    config: FromDishka[CreatorConfig],
) -> None:
    user_id = manager.dialog_data.get("selected_user_id")
    if not user_id or user_id == config.creator_id:
        await call.answer("❌ Этого пользователя удалить нельзя", show_alert=True)
        return
    deleted = await moderation.delete_user(user_id)
    if not deleted:
        await call.answer("❌ Пользователь не найден", show_alert=True)
        return
    manager.dialog_data.pop("selected_user_id", None)
    await call.answer("🗑 Пользователь удалён", show_alert=True)
    await manager.switch_to(AdminPanelSG.users_list)

def build_user_windows() -> list[Window]:
    return [
        Window(
            Format(
                "<b>👥 Пользователи</b>\n\nВсего: {total_users}\n\n"
                "💬 Напечатайте username или ID — отфильтрую список."
            ),
            Format("\n\n🔍 Поиск: <i>{query}</i>", when="has_query"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="user_select",
                    item_id_getter=lambda x: x[1],
                    items="users",
                    on_click=on_user_selected,
                ),
                id="users_scroll",
                width=1,
                height=5,
                hide_on_single_page=True,
            ),
            Button(
                Format("{sort_btn}"),
                id="users_sort",
                on_click=_cycle_option("users_sort", _user_sorts()),
            ),
            Button(
                Format("{filter_btn}"),
                id="users_filter",
                on_click=_cycle_option("users_filter", _user_filters()),
            ),
            Button(
                Const("✖️ Сброс поиска"),
                id="user_search_reset",
                on_click=on_user_search_reset,
                when="has_query",
            ),
            SwitchTo(
                Const("🛡 Админы расписания"),
                id="schedule_admins_open",
                state=AdminPanelSG.schedule_admins,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_users", state=AdminPanelSG.main),
            MessageInput(on_user_search_input, content_types=["text"]),
            state=AdminPanelSG.users_list,
            getter=get_users_list_data,
        ),
        Window(
            Format("<b>🛡 Админы расписания</b>\n\nВсего: {total}"),
            Const(
                "\n\nОни получают XLSX каждой ревизии и предпубликационные отчёты об аномалиях.",
                when="has_recipients",
            ),
            Const(
                "\n\nСписок пуст — назначайте «🛡 Админ расписания» в карточке "
                "пользователя.",
                when="not has_recipients",
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="schedule_admin_select",
                    item_id_getter=lambda x: x[1],
                    items="users",
                    on_click=on_user_selected,
                ),
                id="schedule_admins_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
                when="has_recipients",
            ),
            SwitchTo(Const("◀️ Назад"), id="back_users_schedule_admins", state=AdminPanelSG.users_list),
            state=AdminPanelSG.schedule_admins,
            getter=get_schedule_admins_data,
        ),
        Window(
            Format(
                "<b>👤 {username}</b>  <code>{user_id}</code>\n\n"
                "<b>Роль:</b> {role}\n"
                "<b>Админ расписания:</b> {schedule_admin_status}\n"
                "<b>Статус:</b> {ban_status}\n"
                "<b>Уведомления:</b> {notify_status}\n\n"
                "<b>Регистрация:</b> {registered_at}\n"
                "<b>Активность:</b> {last_seen}\n"
                "<b>🖱 Кнопки:</b> {button_clicks} · <b>▶️ /start:</b> {start_count}\n\n"
                "<b>Группы:</b> {groups}\n"
                "<b>Преподаватели:</b> {teachers}"
            ),
            Button(
                Format("{ban_button_text}"),
                id="ban_toggle",
                on_click=on_ban_toggle,
                when="can_ban",
            ),
            Button(
                Format("{admin_button_text}"),
                id="schedule_admin_toggle",
                on_click=on_schedule_admin_toggle,
                when="can_toggle_admin",
            ),
            Row(
                SwitchTo(Const("✉️ Написать"), id="user_write", state=AdminPanelSG.user_message_input),
                SwitchTo(
                    Const("🗑 Удалить"),
                    id="user_delete",
                    state=AdminPanelSG.user_del_confirm,
                    when="can_delete",
                ),
            ),
            Button(Const("◀️ Назад"), id="back_to_list", on_click=on_detail_back),
            state=AdminPanelSG.user_detail,
            getter=get_user_detail_data,
        ),
        Window(
            Format(
                "<b>🗑 Удалить пользователя</b>\n\n"
                "Удалить {username} ({user_id})?\n\n"
                "Запись будет удалена безвозвратно — при следующем визите "
                "пользователь зарегистрируется заново."
            ),
            Button(
                Const("🗑 Да, удалить"),
                id="user_delete_confirm",
                on_click=on_user_delete,
            ),
            SwitchTo(Const("◀️ Отмена"), id="user_delete_cancel", state=AdminPanelSG.user_detail),
            state=AdminPanelSG.user_del_confirm,
            getter=get_user_detail_data,
        ),
        Window(
            Const(
                "<b>✉️ Сообщение пользователю</b>\n\n"
                "💬 <b>Пришлите сообщение</b> — текст, фото, файл. "
                "Оно уйдёт пользователю от имени бота."
            ),
            MessageInput(on_user_message_input),
            SwitchTo(Const("◀️ Назад"), id="back_user_detail_msg", state=AdminPanelSG.user_detail),
            state=AdminPanelSG.user_message_input,
        ),
    ]
