import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from aiogram_dialog import Dialog, DialogManager, Window
from aiogram_dialog.api.entities import ChatEvent
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import (
    Button,
    Calendar,
    ManagedCalendar,
    Row,
    ScrollingGroup,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from aiogram_dialog.widgets.widget_event import SimpleEventProcessor
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.application.administration.delivery_errors import DeliveryErrorsService
from timetabler.application.administration.settings import SettingsService
from timetabler.application.administration.stats import StatsService
from timetabler.application.config import AppConfig, CreatorConfig
from timetabler.application.exceptions import SheetAccessError
from timetabler.application.models import DashboardStats, UserAccount
from timetabler.application.recipients.channel import ChannelService
from timetabler.application.recipients.group_chat import GroupChatNotConfigurableError, GroupChatService
from timetabler.application.recipients.study_group import (
    GroupAliasTooLongError,
    StudyGroupInUseError,
    StudyGroupService,
)
from timetabler.application.recipients.user import UserService
from timetabler.application.recipients.user_directory import UserDirectory
from timetabler.application.scheduling.browse import fuzzy_match
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.poller import next_study_day, schedule_today
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.publishing.resend_day import ResendDay
from timetabler.application.scheduling.revisions import RevisionService
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.domain.recipients import ChannelStatus, GroupChatStatus
from timetabler.domain.revisions import Revision, RevisionStatus
from timetabler.domain.users import SubgroupMode, User, UserRole
from timetabler.presentation.admin_dialogs.broadcast import build_broadcast_windows
from timetabler.presentation.messages import fmt_age, section, subgroup_markup
from timetabler.presentation.messages import preview as schedule_preview
from timetabler.presentation.messages.chat_log import render_chat_html
from timetabler.presentation.messages.day_schedule import with_schedule_notice
from timetabler.presentation.telegram import TelegramNotifier, TelegramScheduleSender


class AdminPanelSG(StatesGroup):
    main = State()
    users_list = State()
    user_detail = State()
    user_del_confirm = State()
    delivery_errors = State()
    delivery_error_detail = State()
    xlsx_recipients = State()
    user_message_input = State()
    chats_list = State()
    chat_detail = State()
    chat_del_confirm = State()
    chat_log = State()
    groups_list = State()
    group_detail = State()
    group_users = State()
    group_del_confirm = State()
    group_alias_edit = State()
    sheets_list = State()
    sheet_detail = State()
    sheet_set_input = State()
    sheets_settings = State()
    setting_input = State()
    schedule_view = State()
    schedule_day = State()
    channels_list = State()
    channel_detail = State()
    bc_menu = State()
    bc_pick = State()
    bc_min_input = State()
    bc_compose = State()
    bc_confirm = State()
    bc_schedule = State()
    bc_status = State()


def _is_creator(dialog_manager: DialogManager, config: CreatorConfig) -> bool:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    return bool(event_from_user and event_from_user.id == config.creator_id)


def _format_groups(groups: list[int]) -> str:
    return ", ".join(map(str, groups)) if groups else "—"


def _format_teachers(teachers: list[str]) -> str:
    return ", ".join(teachers) if teachers else "—"


def _user_label(user_id: int, username: str | None) -> str:
    return f"@{username}" if username else str(user_id)


def _user_button_label(user: User) -> str:
    label = _user_label(user.user_id, user.username)
    group = (
        str(user.main_group)
        if user.main_group is not None
        else (user.groups[0] if user.groups else None)
    )
    return f"{label} · {group}" if group else label


def format_admin_stats(
    stats: DashboardStats,
    active_chats: int,
    total_chats: int,
    enabled_channels: int,
    total_channels: int,
    last_revision: Revision | None,
    tz: str,
    heartbeat_alert_seconds: int = 600,
    now: datetime | None = None,
) -> str:
    users = stats.users
    user_rows = [
        f"🟢 активные: {users.active_24h} за 24ч · {users.active_7d} за 7д",
        f"🆕 новые: {users.new_24h} за 24ч · {users.new_7d} за 7д",
    ]
    flags = []
    if users.banned:
        flags.append(f"🔴 {users.banned} забанено")
    if users.notifications_off:
        flags.append(f"🔕 {users.notifications_off} без уведомлений")
    if flags:
        user_rows.append(" · ".join(flags))

    delivery_rows = [
        f"💬 чаты {active_chats}/{total_chats} · 📢 каналы {enabled_channels}/{total_channels}",
        f"📮 ошибки доставки за 7д: {stats.delivery_errors_7d}",
    ]
    if stats.median_latency_seconds is not None:
        delivery_rows.append(
            f"⏱ детект → рассылка: медиана {int(stats.median_latency_seconds)} с"
        )

    system_rows = []
    if stats.poller_age_seconds is not None:
        age = stats.poller_age_seconds
        if age < heartbeat_alert_seconds:
            system_rows.append(f"💓 опрос таблиц: {fmt_age(age)} назад")
        else:
            system_rows.append(f"💔 опрос таблиц: ПРОСТОЙ {fmt_age(age)}!")
    if last_revision is not None:
        moment = (
            last_revision.published_at
            or last_revision.settled_at
            or last_revision.detected_at
        )
        local = moment.astimezone(ZoneInfo(tz)).strftime("%d.%m %H:%M")
        system_rows.append(
            f"📅 ревизия #{last_revision.id} "
            f"на {last_revision.for_date.strftime('%d.%m')} · {local}"
        )

    sections = [
        section(f"👥 Пользователи — {users.total}", user_rows),
        section("📡 Рассылка", delivery_rows),
        section("⚙️ Система", system_rows),
    ]
    if users.top_groups:
        sections.append(
            section(
                "🎓 Топ групп",
                [f"{g} — {n} подписчиков" for g, n in users.top_groups],
            )
        )
    if users.top_active:
        sections.append(
            section(
                "🔥 Топ активных",
                [
                    f"{name} — 🖱 {clicks} · ▶️ {starts}"
                    for name, clicks, starts in users.top_active
                ],
            )
        )
    stamp = ""
    if now is not None:
        stamp_time = now.astimezone(ZoneInfo(tz))
        stamp = f"\n\n<i>Обновлено: {stamp_time.strftime('%d.%m.%Y %H:%M:%S')}</i>"
    return "\n\n".join(part for part in sections if part) + stamp


@inject
async def get_admin_main_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserService],
    group_chat_service: FromDishka[GroupChatService],
    channel_service: FromDishka[ChannelService],
    revision_service: FromDishka[RevisionService],
    stats_service: FromDishka[StatsService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    users = await user_service.list_users()
    chats = await group_chat_service.list_chats()
    channels = await channel_service.list_channels()
    stats = await stats_service.dashboard(datetime.now(ZoneInfo("UTC")))
    last_revision = await revision_service.get_latest_published()
    active_chats = sum(1 for c in chats if c.status == GroupChatStatus.ACTIVE)
    enabled_channels = sum(1 for c in channels if c.status == ChannelStatus.APPROVED)
    return {
        "total_users": len(users),
        "total_chats": len(chats),
        "stats": format_admin_stats(
            stats, active_chats, len(chats), enabled_channels, len(channels),
            last_revision, app_config.revisions.update_timezone,
            app_config.poller.heartbeat_alert_seconds,
            datetime.now(ZoneInfo("UTC")),
        ),
    }


def _user_icons(user: User, creator_id: int, bot_blocked: bool = False) -> str:
    if user.user_id == creator_id:
        return "👑 "
    icons = ""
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
        ("muted", "🔕 без звука"),
        ("banned", "🔴 забанены"),
        ("blocked", "🚫 заблокировали бота"),
    )


def _user_filter_match(account: UserAccount, flt: str) -> bool:
    user = account.user
    if flt == "student":
        return user.role == UserRole.STUDENT
    if flt == "teacher":
        return user.role == UserRole.TEACHER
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
        accounts = [a for a in accounts if _user_filter_match(a, flt)]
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
        AdminPanelSG.xlsx_recipients.state: "xlsx_recipients",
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
    app_config: FromDishka[AppConfig],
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
    tz = ZoneInfo(app_config.revisions.update_timezone)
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
        "xlsx_button_text": (
            "📊 XLSX-рассылка: ✅" if user.xlsx_recipient
            else "📊 XLSX-рассылка: ❌"
        ),
    }


@inject
async def on_ban_toggle(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
    config: FromDishka[CreatorConfig],
) -> None:
    user_id = manager.dialog_data.get("selected_user_id")
    target = await user_service.get_by_id(user_id) if user_id else None
    if not target:
        await call.answer("❌ Пользователь не найден", show_alert=True)
        return

    if target.user_id == config.creator_id or target.user_id == call.from_user.id:
        await call.answer("❌ Нельзя заблокировать этого пользователя", show_alert=True)
        return

    updated = await user_service.set_banned(target.user_id, not target.is_banned)
    if updated:
        await call.answer(
            "🟢 Пользователь разблокирован" if not updated.is_banned else "🔴 Пользователь заблокирован",
            show_alert=True,
        )
    else:
        await call.answer("❌ Не удалось обновить", show_alert=True)


@inject
async def on_xlsx_toggle(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
) -> None:
    user_id = manager.dialog_data.get("selected_user_id")
    target = await user_service.get_by_id(user_id) if user_id else None
    if not target:
        await call.answer("❌ Пользователь не найден", show_alert=True)
        return
    updated = await user_service.set_xlsx_recipient(
        target.user_id, not target.xlsx_recipient
    )
    if updated:
        await call.answer(
            "📊 XLSX-рассылка включена" if updated.xlsx_recipient
            else "📊 XLSX-рассылка выключена"
        )
    else:
        await call.answer("❌ Не удалось обновить", show_alert=True)


@inject
async def get_xlsx_recipients_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserService],
    config: FromDishka[CreatorConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    recipients = await user_service.xlsx_recipients()
    return {
        "users": _user_rows(recipients, config.creator_id),
        "total": len(recipients),
        "has_recipients": bool(recipients),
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
        "xlsx_recipients": AdminPanelSG.xlsx_recipients,
    }
    await manager.switch_to(
        targets.get(manager.dialog_data.get("user_detail_back") or "", AdminPanelSG.users_list)
    )


@inject
async def on_user_delete(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
    config: FromDishka[CreatorConfig],
) -> None:
    user_id = manager.dialog_data.get("selected_user_id")
    if not user_id or user_id == config.creator_id:
        await call.answer("❌ Этого пользователя удалить нельзя", show_alert=True)
        return
    deleted = await user_service.delete_user(user_id)
    if not deleted:
        await call.answer("❌ Пользователь не найден", show_alert=True)
        return
    manager.dialog_data.pop("selected_user_id", None)
    await call.answer("🗑 Пользователь удалён", show_alert=True)
    await manager.switch_to(AdminPanelSG.users_list)


def _error_kind_icons() -> dict[str, str]:
    return {"dm": "👤", "chat": "💬", "channel": "📢"}


def _is_blocked_error(error: str | None) -> bool:
    return bool(error) and "forbidden" in (error or "").lower()


@inject
async def get_delivery_errors_data(
    dialog_manager: DialogManager,
    delivery_errors: FromDishka[DeliveryErrorsService],
    user_service: FromDishka[UserService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    tz = ZoneInfo(app_config.revisions.update_timezone)
    rows = await delivery_errors.recent_failed(50)
    flt = dialog_manager.dialog_data.get("errors_filter") or "all"
    blocked = [r for r in rows if _is_blocked_error(r.error)]
    other = [r for r in rows if not _is_blocked_error(r.error)]
    shown = rows if flt == "all" else blocked if flt == "blocked" else other
    users = {
        r.chat_id: await user_service.get_by_id(r.chat_id)
        for r in shown
        if r.kind == "dm"
    }
    items = []
    for r in shown:
        when = (
            r.sent_at.astimezone(tz).strftime("%d.%m %H:%M")
            if r.sent_at
            else "—"
        )
        icon = _error_kind_icons().get(r.kind, "❓")
        day = f"{r.for_date.strftime('%d.%m')} · " if r.for_date else ""
        user = users.get(r.chat_id)
        who = (
            f"@{user.username}"
            if user is not None and user.username
            else str(r.chat_id)
        )
        items.append(
            (f"{icon} {day}{when} · {who}", str(r.id)),
        )
    return {
        "errors": items,
        "has_errors": bool(items),
        "filter": flt,
        "all_btn": f"{'🟢' if flt == 'all' else '⚪'} Все ({len(rows)})",
        "blocked_btn": (
            f"{'🟢' if flt == 'blocked' else '⚪'} 🚫 Заблокировали бота ({len(blocked)})"
        ),
        "other_btn": (
            f"{'🟢' if flt == 'other' else '⚪'} ❌ Ошибки ({len(other)})"
        ),
    }


def _errors_filter(
    mode: str,
) -> Callable[[CallbackQuery, Button, DialogManager], Awaitable[None]]:
    async def handler(
        call: CallbackQuery, button: Button, manager: DialogManager
    ) -> None:
        manager.dialog_data["errors_filter"] = mode
        await call.answer()
    return handler


@inject
async def on_error_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["selected_error_id"] = int(item_id)
    await manager.switch_to(AdminPanelSG.delivery_error_detail)


@inject
async def get_error_detail_data(
    dialog_manager: DialogManager,
    delivery_errors: FromDishka[DeliveryErrorsService],
    user_service: FromDishka[UserService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    delivery_id = dialog_manager.dialog_data.get("selected_error_id")
    if not delivery_id:
        return {}
    row = await delivery_errors.get_failed(int(delivery_id))
    if row is None:
        return {}
    tz = ZoneInfo(app_config.revisions.update_timezone)
    icon = _error_kind_icons().get(row.kind, "❓")
    user = await user_service.get_by_id(row.chat_id) if row.kind == "dm" else None
    user_label = (
        f"@{user.username} ({user.user_id})" if user and user.username
        else str(user.user_id) if user else "—"
    )
    return {
        "when": (
            row.sent_at.astimezone(tz).strftime("%d.%m.%Y %H:%M")
            if row.sent_at
            else "—"
        ),
        "day": row.for_date.strftime("%d.%m.%Y") if row.for_date else "—",
        "kind": f"{icon} {row.kind}",
        "chat_id": row.chat_id,
        "error": row.error or "unknown error",
        "user_label": user_label,
        "has_user": user is not None,
    }


@inject
async def on_error_user(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    delivery_errors: FromDishka[DeliveryErrorsService],
) -> None:
    delivery_id = manager.dialog_data.get("selected_error_id")
    row = await delivery_errors.get_failed(int(delivery_id)) if delivery_id else None
    if row is None or row.kind != "dm":
        await call.answer("❌ Не личная доставка", show_alert=True)
        return
    manager.dialog_data["user_detail_back"] = "delivery_error_detail"
    manager.dialog_data["selected_user_id"] = row.chat_id
    await manager.switch_to(AdminPanelSG.user_detail)


@inject
async def on_error_delete(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    delivery_errors: FromDishka[DeliveryErrorsService],
) -> None:
    delivery_id = manager.dialog_data.get("selected_error_id")
    if delivery_id and await delivery_errors.delete(int(delivery_id)):
        await call.answer("🗑 Запись об ошибке удалена")
    else:
        await call.answer("⚠️ Уже удалена")
    manager.dialog_data.pop("selected_error_id", None)
    await manager.switch_to(AdminPanelSG.delivery_errors)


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
    app_config: FromDishka[AppConfig],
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
        total, app_config.revisions.update_timezone,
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


@inject
async def get_channels_list_data(
    dialog_manager: DialogManager,
    channel_service: FromDishka[ChannelService],
    **kwargs: Any,
) -> dict[str, Any]:
    icons = {"pending": "⏳", "approved": "🟢", "disabled": "🔴"}
    channels = await channel_service.list_channels()
    channels_data = [
        (f"{icons.get(c.status, '❔')} {c.title or c.chat_id}", str(c.chat_id))
        for c in channels
    ]
    return {"channels": channels_data, "total_channels": len(channels)}


async def on_channel_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["selected_channel_id"] = int(item_id)
    await manager.switch_to(AdminPanelSG.channel_detail)


@inject
async def get_channel_detail_data(
    dialog_manager: DialogManager,
    channel_service: FromDishka[ChannelService],
    **kwargs: Any,
) -> dict[str, Any]:
    labels = {"pending": "⏳ Ожидает одобрения", "approved": "🟢 Включён", "disabled": "🔴 Отключён"}
    chat_id = dialog_manager.dialog_data.get("selected_channel_id")
    channel = await channel_service.get_by_id(chat_id) if chat_id else None
    if not channel:
        return {}
    return {
        "chat_id": channel.chat_id,
        "title": channel.title or "—",
        "status": labels.get(channel.status, channel.status),
        "added_at": channel.created_at.strftime("%d.%m.%Y %H:%M"),
        "is_pending": channel.status == ChannelStatus.PENDING,
        "is_approved": channel.status == ChannelStatus.APPROVED,
        "is_disabled": channel.status == ChannelStatus.DISABLED,
    }


@inject
async def on_channel_approve_btn(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    channel_service: FromDishka[ChannelService],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None or call.bot is None:
        return
    await channel_service.approve(chat_id)
    try:
        await call.bot.send_message(chat_id, "✅ Бот подключён — сюда будет приходить расписание.")
    except TelegramAPIError:
        pass
    await call.answer("✅ Канал одобрен")
    await manager.update({})


@inject
async def on_channel_enable(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    channel_service: FromDishka[ChannelService],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None:
        return
    await channel_service.approve(chat_id)
    await call.answer("🟢 Канал включён")
    await manager.update({})


@inject
async def on_channel_disable(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    channel_service: FromDishka[ChannelService],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None:
        return
    await channel_service.disable(chat_id)
    await call.answer("🔴 Канал отключён")
    await manager.update({})


@inject
async def on_channel_schedule(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    schedule_sender: FromDishka[TelegramScheduleSender],
    app_config: FromDishka[AppConfig],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None:
        return
    try:
        target = next_study_day(
            schedule_today(app_config.revisions.update_timezone)
        )
        day = await schedule_catalog.day_schedule(target)
        sent = await schedule_sender.send_channel_schedule(
            chat_id, target, day
        )
    except TelegramAPIError as e:
        await call.answer(f"❌ Не смог отправить: {e.message}", show_alert=True)
        return
    if not sent:
        await call.answer("❌ Нет расписания", show_alert=True)
        return
    await call.answer("✅ Расписание отправлено")


@inject
async def on_channel_delete(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    channel_service: FromDishka[ChannelService],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None:
        return
    if call.bot is not None:
        try:
            await call.bot.leave_chat(chat_id)
        except TelegramAPIError:
            pass
    await channel_service.remove(chat_id)
    await call.answer("🗑 Канал удалён, я вышел из него")
    await manager.switch_to(AdminPanelSG.channels_list)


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
    user_service: FromDishka[UserService],
    config: FromDishka[CreatorConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    group_id = dialog_manager.dialog_data.get("selected_group_id")
    if not group_id:
        return {}
    users = await user_service.list_by_group(group_id)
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


@inject
async def get_sheets_list_data(
    dialog_manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    sources = {s.weekday: s for s in await sheets_service.list_sources()}
    sheets_data = []
    for weekday in range(6):
        source = sources.get(weekday)
        spreadsheet_id = source.spreadsheet_id if source else None
        sheets_data.append((
            f"{app_config.weekdays_short[weekday]} — {spreadsheet_id or '—'}",
            str(weekday),
        ))
    return {"sheets": sheets_data}


async def on_weekday_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["selected_weekday"] = int(item_id)
    await manager.switch_to(AdminPanelSG.sheet_detail)


@inject
async def get_sheet_detail_data(
    dialog_manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    weekday = dialog_manager.dialog_data.get("selected_weekday")
    if weekday is None:
        return {}

    source = await sheets_service.get_source(weekday)
    return {
        "weekday_name": app_config.weekdays_short[weekday],
        "spreadsheet_id": (source.spreadsheet_id if source else None) or "—",
        "last_header": (source.last_header if source else None) or "—",
        "has_id": bool(source and source.spreadsheet_id),
    }


@inject
async def on_sheet_clear(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
) -> None:
    weekday = manager.dialog_data.get("selected_weekday")
    if weekday is None:
        await call.answer("❌ День не выбран", show_alert=True)
        return

    await sheets_service.set_spreadsheet(weekday, None)
    await call.answer("🗑 ID очищен", show_alert=True)
    await manager.switch_to(AdminPanelSG.sheets_list)


@inject
async def on_sheet_id_input(
    message: Message,
    widget: MessageInput,
    manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
    settings_service: FromDishka[SettingsService],
    app_config: FromDishka[AppConfig],
) -> None:
    weekday = manager.dialog_data.get("selected_weekday")
    if weekday is None:
        await manager.switch_to(AdminPanelSG.sheets_list)
        return

    text = (message.text or "").strip()
    url_match = re.search(app_config.sheets_settings.spreadsheet_url_pattern, text)
    spreadsheet_id = url_match.group(1) if url_match else text

    if not re.fullmatch(app_config.sheets_settings.spreadsheet_id_pattern, spreadsheet_id):
        await message.answer(
            "❌ Не похоже на ID таблицы\n\n"
            "<i>Пришлите ID или ссылку вида docs.google.com/spreadsheets/d/&lt;ID&gt;/edit</i>"
        )
        return

    settings = await settings_service.get_sheets_settings()
    try:
        probe = await sheets_service.probe_spreadsheet(spreadsheet_id, settings.date_cell)
    except SheetAccessError as e:
        await message.answer(f"❌ Таблица недоступна: {e}")
        return
    except Exception:
        logging.getLogger(__name__).exception(
            "Unexpected error reading sheet %s", spreadsheet_id
        )
        await message.answer("❌ Не удалось прочитать таблицу (подробности в логах)")
        return
    if not probe.ok:
        text = f"❌ Таблица недоступна: {probe.error}"
        if probe.service_account_email:
            text += (
                f"\n\n💡 Расшарьте её на сервисный аккаунт:\n"
                f"<code>{probe.service_account_email}</code>"
            )
        await message.answer(text)
        return

    await sheets_service.set_spreadsheet(weekday, spreadsheet_id)
    await message.answer("✅ Таблица привязана")
    await manager.switch_to(AdminPanelSG.sheets_list)


def _picked_schedule_date(manager: DialogManager, app_config: AppConfig) -> date:
    raw = manager.dialog_data.get("schedule_date")
    if raw:
        return date.fromisoformat(raw)
    return next_study_day(schedule_today(app_config.revisions.update_timezone))


async def _open_schedule_day(
    event: ChatEvent,
    manager: DialogManager,
    for_date: date,
    schedule_catalog: ScheduleCatalog,
) -> None:
    viewer = manager.middleware_data.get("event_from_user")
    day = await schedule_catalog.day_schedule(for_date, viewer.id if viewer else None)
    if not day.by_group:
        if isinstance(event, CallbackQuery):
            await event.answer("❌ Нет расписания на этот день", show_alert=True)
        return
    manager.dialog_data["schedule_date"] = for_date.isoformat()
    await manager.switch_to(AdminPanelSG.schedule_day)


@inject
async def on_schedule_date_selected(
    event: ChatEvent,
    widget: ManagedCalendar,
    manager: DialogManager,
    selected_date: date,
    schedule_catalog: FromDishka[ScheduleCatalog],
) -> None:
    await _open_schedule_day(event, manager, selected_date, schedule_catalog)


@inject
async def on_schedule_today(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    app_config: FromDishka[AppConfig],
) -> None:
    await _open_schedule_day(
        call, manager,
        schedule_today(app_config.revisions.update_timezone), schedule_catalog,
    )


@inject
async def on_schedule_tomorrow(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    app_config: FromDishka[AppConfig],
) -> None:
    await _open_schedule_day(
        call, manager,
        next_study_day(schedule_today(app_config.revisions.update_timezone)),
        schedule_catalog,
    )


@inject
async def get_schedule_view_data(
    dialog_manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    study_group_service: FromDishka[StudyGroupService],
    revision_service: FromDishka[RevisionService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    target = _picked_schedule_date(dialog_manager, app_config)
    viewer = dialog_manager.middleware_data.get("event_from_user")
    day = await schedule_catalog.day_schedule(target, viewer.id if viewer else None)
    preview = schedule_preview(day, target, app_config)
    groups = await study_group_service.list_groups()
    weekday = app_config.weekdays_short[target.weekday()]

    published = await revision_service.get_published(target)
    settling = await revision_service.get_settling(target)
    pending = next(
        (
            r
            for r in await revision_service.get_by_status(RevisionStatus.PENDING_APPROVAL)
            if r.for_date == target
        ),
        None,
    )
    if pending is not None:
        revision_status = f"⏸ ожидает аппрува — рев. #{pending.id}"
    elif settling is not None:
        revision_status = f"⏳ собирается — рев. #{settling.id}"
    elif published is not None:
        revision_status = f"✅ опубликовано — рев. #{published.id}"
    else:
        revision_status = "нет ревизии"

    return {
        "schedule_date": f"{target.strftime('%d.%m.%Y')} ({weekday})",
        "groups": preview.groups if preview else 0,
        "lessons": preview.lessons if preview else 0,
        "has_schedule": preview is not None,
        "schedule_groups": [(str(g.group_id), str(g.group_id)) for g in groups],
        "revision_status": revision_status,
        "has_pending": pending is not None,
    }


async def _pending_for_date(
    manager: DialogManager,
    revision_service: RevisionService,
    app_config: AppConfig,
) -> Revision | None:
    target = _picked_schedule_date(manager, app_config)
    return next(
        (
            r
            for r in await revision_service.get_by_status(RevisionStatus.PENDING_APPROVAL)
            if r.for_date == target
        ),
        None,
    )


@inject
async def on_revision_approve_day(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    revision_service: FromDishka[RevisionService],
    publish_revision: FromDishka[PublishRevision],
    app_config: FromDishka[AppConfig],
) -> None:
    revision = await _pending_for_date(manager, revision_service, app_config)
    if revision is None:
        await call.answer("⚠️ Нет ревизии на аппрув", show_alert=True)
        return
    await publish_revision.execute(revision)
    await call.answer("✅ Опубликовано", show_alert=True)


@inject
async def on_revision_reject_day(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    revision_service: FromDishka[RevisionService],
    app_config: FromDishka[AppConfig],
) -> None:
    revision = await _pending_for_date(manager, revision_service, app_config)
    if revision is None:
        await call.answer("⚠️ Нет ревизии на реджект", show_alert=True)
        return
    await revision_service.set_status(revision.id, RevisionStatus.REJECTED)
    await call.answer("❌ Ревизия отклонена", show_alert=True)


async def _send_schedule_preview(
    call: CallbackQuery,
    manager: DialogManager,
    group_id: int | None,
    schedule_catalog: ScheduleCatalog,
    notifier: TelegramNotifier,
    app_config: AppConfig,
    user_service: UserService,
) -> None:
    target = _picked_schedule_date(manager, app_config)
    day = await schedule_catalog.day_schedule(target, call.from_user.id)
    user = await user_service.get_by_id(call.from_user.id)
    mode = user.mode_for(group_id) if user and group_id is not None else SubgroupMode.ALL
    preview = schedule_preview(
        day, target, app_config, group_id, mode=mode, is_compact=True
    )
    if preview is None:
        await call.answer("❌ Нет расписания", show_alert=True)
        return
    markup = (
        subgroup_markup(group_id, target, mode)
        if group_id is not None and group_id in day.split
        else None
    )
    blocks = preview.blocks
    blocks = with_schedule_notice(blocks, day, app_config)
    await notifier.send_rich_to_creator(blocks, markup)
    await call.answer()


@inject
async def on_schedule_group_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    schedule_catalog: FromDishka[ScheduleCatalog],
    notifier: FromDishka[TelegramNotifier],
    app_config: FromDishka[AppConfig],
    user_service: FromDishka[UserService],
) -> None:
    await _send_schedule_preview(
        call, manager, int(item_id),
        schedule_catalog, notifier, app_config, user_service,
    )


@inject
async def on_schedule_all_groups(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    notifier: FromDishka[TelegramNotifier],
    app_config: FromDishka[AppConfig],
    user_service: FromDishka[UserService],
) -> None:
    await _send_schedule_preview(
        call, manager, None,
        schedule_catalog, notifier, app_config, user_service,
    )


async def _send_schedule_xlsx(
    call: CallbackQuery, for_date: date, sheets_service: SheetsService
) -> None:
    if call.bot is None or call.from_user is None:
        return
    status_msg = None
    if isinstance(call.message, Message):
        status_msg = await call.message.answer("⏳ Генерирую XLSX...")
    try:
        content = await sheets_service.export_xlsx(for_date)
    except SheetAccessError as e:
        await call.answer(f"❌ {e}", show_alert=True)
    else:
        if content is None:
            await call.answer("❌ Нет таблицы для этого дня", show_alert=True)
        else:
            await call.bot.send_document(
                call.from_user.id,
                BufferedInputFile(
                    content, filename=f"schedule_{for_date.strftime('%d.%m.%Y')}.xlsx"
                ),
                caption=f"📤 <b>Экспорт расписания:</b> {for_date.strftime('%d.%m.%Y')}",
            )
            await call.answer("✅ Отправлено")
    finally:
        if status_msg is not None:
            try:
                await status_msg.delete()
            except TelegramAPIError:
                pass


@inject
async def on_xlsx_selected(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
    app_config: FromDishka[AppConfig],
) -> None:
    await _send_schedule_xlsx(
        call, _picked_schedule_date(manager, app_config), sheets_service
    )


@inject
async def get_sheets_settings_data(
    dialog_manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    settings = await settings_service.get_sheets_settings()
    cfg = app_config.sheets_settings
    values = {
        cfg.schedule_range_key: settings.schedule_range,
        cfg.date_cell_key: settings.date_cell,
        cfg.poll_interval_key: f"{settings.poll_interval_seconds}с",
        cfg.lookahead_poll_key: f"{settings.lookahead_poll_seconds}с",
        cfg.confirmation_key: "вкл" if settings.require_confirmation else "выкл",
    }
    items = [
        (f"{cfg.emojis.get(key, '⚙️')} {label} = {values[key]}", key)
        for key, label in cfg.fields
    ]
    return {"settings_items": items}


@inject
async def on_setting_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    settings_service: FromDishka[SettingsService],
    app_config: FromDishka[AppConfig],
) -> None:
    cfg = app_config.sheets_settings
    if item_id == cfg.confirmation_key:
        settings = await settings_service.get_sheets_settings()
        enabled = not settings.require_confirmation
        await settings_service.set(cfg.confirmation_key, "1" if enabled else "0")
        await call.answer(
            "🟢 Подтверждение включено" if enabled else "🔴 Подтверждение выключено",
            show_alert=True,
        )
        return
    manager.dialog_data["setting_key"] = item_id
    await manager.switch_to(AdminPanelSG.setting_input)


@inject
async def get_setting_input_data(
    dialog_manager: DialogManager,
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    key = dialog_manager.dialog_data.get("setting_key") or ""
    label = dict(app_config.sheets_settings.fields).get(key, "?")
    return {"setting_label": label[:1].upper() + label[1:]}


@inject
async def on_setting_input(
    message: Message,
    widget: MessageInput,
    manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    app_config: FromDishka[AppConfig],
) -> None:
    cfg = app_config.sheets_settings
    key = manager.dialog_data.get("setting_key")
    if key not in dict(cfg.text_fields):
        await manager.switch_to(AdminPanelSG.sheets_settings)
        return

    text = (message.text or "").strip()

    if key == cfg.schedule_range_key:
        if not re.fullmatch(cfg.a1_range_pattern, text):
            await message.answer("❌ Диапазон должен быть вида A1:I100, без имени листа")
            return
        await settings_service.set(key, text.upper())
        await message.answer("✅ Диапазон сохранён")
    elif key == cfg.date_cell_key:
        if not re.fullmatch(cfg.a1_cell_pattern, text):
            await message.answer("❌ Ячейка должна быть вида A1")
            return
        await settings_service.set(key, text.upper())
        await message.answer("✅ Ячейка сохранена")
    elif key in cfg.interval_keys:
        if not text.isdigit() or int(text) < cfg.min_poll_interval_seconds:
            await message.answer(
                f"❌ Интервал должен быть целым числом секунд (минимум {cfg.min_poll_interval_seconds})"
            )
            return
        await settings_service.set(key, text)
        await message.answer("✅ Интервал сохранён")

    await manager.switch_to(AdminPanelSG.sheets_settings)


@inject
async def on_resend_day(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    resend_day: FromDishka[ResendDay],
    app_config: FromDishka[AppConfig],
) -> None:
    target = _picked_schedule_date(manager, app_config)
    await call.answer("📤 Дошлю тем, у кого нет свежего расписания…")
    revision_id = await resend_day.execute(target)
    if revision_id is None:
        await call.answer("❌ Нет опубликованной ревизии за этот день", show_alert=True)


@inject
async def on_reparse_day(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
    app_config: FromDishka[AppConfig],
) -> None:
    target = _picked_schedule_date(manager, app_config)
    await sheets_service.set_last_hash(target.weekday(), "")
    await call.answer(
        "🔄 Лист будет перечитан на ближайшем опросе (до 3 минут)",
        show_alert=True,
    )


async def on_dash_refresh(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    await call.answer("🔄")


def build_admin_panel_dialog() -> Dialog:
    return Dialog(
        Window(
            Format(
                "🔧 <b>Админ-панель</b>\n\n"
                "{stats}\n\n"
                "Выберите раздел:"
            ),
            SwitchTo(Const("👥 Пользователи"), id="sec_users", state=AdminPanelSG.users_list),
            Row(
                SwitchTo(Const("📊 Таблицы"), id="sec_sheets", state=AdminPanelSG.sheets_list),
                SwitchTo(Const("🎓 Группы"), id="sec_groups", state=AdminPanelSG.groups_list),
            ),
            SwitchTo(Const("📅 Расписание"), id="sec_schedule", state=AdminPanelSG.schedule_view),
            Row(
                SwitchTo(Const("💬 Чаты"), id="sec_chats", state=AdminPanelSG.chats_list),
                SwitchTo(Const("📢 Каналы"), id="sec_channels", state=AdminPanelSG.channels_list),
            ),
            Row(
                SwitchTo(Const("📣 Рассылка"), id="sec_broadcast", state=AdminPanelSG.bc_menu),
                SwitchTo(Const("⚠️ Ошибки"), id="sec_errors", state=AdminPanelSG.delivery_errors),
            ),
            SwitchTo(Const("⚙️ Настройки"), id="sec_settings", state=AdminPanelSG.sheets_settings),
            Button(Const("🔄 Обновить"), id="dash_refresh", on_click=on_dash_refresh),
            state=AdminPanelSG.main,
            getter=get_admin_main_data,
        ),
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
                Const("📊 XLSX-получатели"),
                id="xlsx_recipients_open",
                state=AdminPanelSG.xlsx_recipients,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_users", state=AdminPanelSG.main),
            MessageInput(on_user_search_input, content_types=["text"]),
            state=AdminPanelSG.users_list,
            getter=get_users_list_data,
        ),
        Window(
            Format("<b>📊 XLSX-получатели</b>\n\nВсего: {total}"),
            Const(
                "\n\nЭтим людям при выходе расписания уходит xlsx-файл.",
                when="has_recipients",
            ),
            Const(
                "\n\nСписок пуст — включайте «📊 XLSX-рассылка» в карточке "
                "пользователя.",
                when="not has_recipients",
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="xlsx_recipient_select",
                    item_id_getter=lambda x: x[1],
                    items="users",
                    on_click=on_user_selected,
                ),
                id="xlsx_recipients_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
                when="has_recipients",
            ),
            SwitchTo(Const("◀️ Назад"), id="back_users_xlsx", state=AdminPanelSG.users_list),
            state=AdminPanelSG.xlsx_recipients,
            getter=get_xlsx_recipients_data,
        ),
        Window(
            Format(
                "<b>👤 {username}</b>  <code>{user_id}</code>\n\n"
                "<b>Роль:</b> {role}\n"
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
                Format("{xlsx_button_text}"),
                id="xlsx_toggle",
                on_click=on_xlsx_toggle,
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
            Const("<b>⚠️ Ошибки доставки</b>"),
            Const(
                "\n\nПоследние ошибки при рассылке расписания.",
                when="has_errors",
            ),
            Const(
                "\n\nОшибок нет — всё доставляется. 🎉",
                when="not has_errors",
            ),
            Button(Format("{all_btn}"), id="err_f_all", on_click=_errors_filter("all")),
            Row(
                Button(Format("{blocked_btn}"), id="err_f_blocked", on_click=_errors_filter("blocked")),
                Button(Format("{other_btn}"), id="err_f_other", on_click=_errors_filter("other")),
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="delivery_error_select",
                    item_id_getter=lambda x: x[1],
                    items="errors",
                    on_click=SimpleEventProcessor(on_error_selected),
                ),
                id="delivery_errors_scroll",
                width=1,
                height=8,
                hide_on_single_page=True,
                when="has_errors",
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_errors", state=AdminPanelSG.main),
            state=AdminPanelSG.delivery_errors,
            getter=get_delivery_errors_data,
        ),
        Window(
            Format(
                "<b>⚠️ Ошибка доставки</b>\n\n"
                "<b>Когда:</b> {when}\n"
                "<b>День расписания:</b> {day}\n"
                "<b>Куда:</b> {kind} · <code>{chat_id}</code>\n"
                "<b>Пользователь:</b> {user_label}\n\n"
                "<b>Ошибка:</b>\n<code>{error}</code>"
            ),
            Button(
                Const("👤 К пользователю"),
                id="err_to_user",
                on_click=on_error_user,
                when="has_user",
            ),
            Button(
                Const("🗑 Удалить запись"),
                id="err_delete",
                on_click=on_error_delete,
            ),
            SwitchTo(
                Const("◀️ Назад"),
                id="err_detail_back",
                state=AdminPanelSG.delivery_errors,
            ),
            state=AdminPanelSG.delivery_error_detail,
            getter=get_error_detail_data,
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
        Window(
            Format("<b>📢 Каналы</b>\n\nВсего: {total_channels}"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="channel_select",
                    item_id_getter=lambda x: x[1],
                    items="channels",
                    on_click=on_channel_selected,
                ),
                id="channels_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_channels", state=AdminPanelSG.main),
            state=AdminPanelSG.channels_list,
            getter=get_channels_list_data,
        ),
        Window(
            Format(
                "<b>📢 Канал</b>\n\n"
                "<b>Название:</b> {title}\n"
                "<b>ID:</b> {chat_id}\n"
                "<b>Статус:</b> {status}\n"
                "<b>Добавлен:</b> {added_at}"
            ),
            Button(Const("✅ Одобрить"), id="ch_approve", on_click=on_channel_approve_btn, when="is_pending"),
            Button(Const("🔴 Отключить"), id="ch_disable", on_click=on_channel_disable, when="is_approved"),
            Button(Const("🟢 Включить"), id="ch_enable", on_click=on_channel_enable, when="is_disabled"),
            Button(Const("📅 Отправить расписание"), id="ch_schedule", on_click=on_channel_schedule, when="is_approved"),
            Button(Const("🗑 Удалить"), id="ch_delete", on_click=on_channel_delete),
            SwitchTo(Const("◀️ Назад"), id="back_to_channels", state=AdminPanelSG.channels_list),
            state=AdminPanelSG.channel_detail,
            getter=get_channel_detail_data,
        ),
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
        Window(
            Const("<b>📊 Таблицы</b>\n\nВыберите день недели:"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="sheet_select",
                    item_id_getter=lambda x: x[1],
                    items="sheets",
                    on_click=on_weekday_selected,
                ),
                id="sheets_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_sheets", state=AdminPanelSG.main),
            state=AdminPanelSG.sheets_list,
            getter=get_sheets_list_data,
        ),
        Window(
            Format(
                "<b>📊 Таблица · {weekday_name}</b>\n\n"
                "<b>ID:</b> {spreadsheet_id}\n"
                "<b>Шапка:</b> {last_header}"
            ),
            SwitchTo(Const("✏️ Задать ID"), id="set_sheet_id", state=AdminPanelSG.sheet_set_input),
            Button(Const("🗑 Очистить ID"), id="clear_sheet_id", on_click=on_sheet_clear, when="has_id"),
            SwitchTo(Const("◀️ Назад"), id="back_sheets", state=AdminPanelSG.sheets_list),
            state=AdminPanelSG.sheet_detail,
            getter=get_sheet_detail_data,
        ),
        Window(
            Format(
                "<b>📊 Таблица · {weekday_name}</b>\n\n"
                "💬 <b>Введите ID таблицы или ссылку</b>:\n"
                "<i>docs.google.com/spreadsheets/d/&lt;ID&gt;/edit</i>"
            ),
            MessageInput(on_sheet_id_input, content_types=["text"]),
            SwitchTo(Const("◀️ Назад"), id="back_sheet_detail", state=AdminPanelSG.sheet_detail),
            state=AdminPanelSG.sheet_set_input,
            getter=get_sheet_detail_data,
        ),
        Window(
            Const("<b>⚙️ Настройки</b>\n\nВыберите параметр:"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="setting_select",
                    item_id_getter=lambda x: x[1],
                    items="settings_items",
                    on_click=SimpleEventProcessor(on_setting_selected),
                ),
                id="settings_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_sheets_settings", state=AdminPanelSG.main),
            state=AdminPanelSG.sheets_settings,
            getter=get_sheets_settings_data,
        ),
        Window(
            Format(
                "<b>⚙️ {setting_label}</b>\n\n"
                "💬 <b>Введите новое значение</b>:"
            ),
            MessageInput(on_setting_input, content_types=["text"]),
            SwitchTo(Const("◀️ Назад"), id="back_setting", state=AdminPanelSG.sheets_settings),
            state=AdminPanelSG.setting_input,
            getter=get_setting_input_data,
        ),
        Window(
            Const(
                "<b>📅 Расписание</b>\n\n"
                "Выберите дату:"
            ),
            Calendar(id="schedule_cal", on_click=on_schedule_date_selected),
            Row(
                Button(Const("📅 Сегодня"), id="sched_today", on_click=on_schedule_today),
                Button(Const("📅 Завтра"), id="sched_tomorrow", on_click=on_schedule_tomorrow),
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_sched", state=AdminPanelSG.main),
            state=AdminPanelSG.schedule_view,
        ),
        Window(
            Format(
                "<b>📅 Расписание</b>\n\n"
                "<b>День:</b> {schedule_date}\n"
                "<b>Групп:</b> {groups}\n"
                "<b>Пар:</b> {lessons}\n"
                "<b>Ревизия:</b> {revision_status}\n\n"
                "Выберите группу для просмотра:"
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="schedule_group_select",
                    item_id_getter=lambda x: x[1],
                    items="schedule_groups",
                    on_click=SimpleEventProcessor(on_schedule_group_selected),
                ),
                id="schedule_groups_scroll",
                width=3,
                height=7,
                hide_on_single_page=True,
                when="has_schedule",
            ),
            Row(
                Button(
                    Const("👥 Все группы"), id="sched_all_groups",
                    on_click=on_schedule_all_groups, when="has_schedule",
                ),
                Button(Const("📤 XLSX"), id="xlsx_selected", on_click=on_xlsx_selected),
            ),
            Row(
                Button(
                    Const("✅ Аппрув"), id="rev_approve_day",
                    on_click=on_revision_approve_day, when="has_pending",
                ),
                Button(
                    Const("❌ Реджект"), id="rev_reject_day",
                    on_click=on_revision_reject_day, when="has_pending",
                ),
            ),
            Row(
                Button(
                    Const("📤 Дослать всем"), id="resend_day",
                    on_click=on_resend_day, when="has_schedule",
                ),
                Button(Const("🔄 Перепарсить"), id="reparse_day", on_click=on_reparse_day),
            ),
            SwitchTo(Const("◀️ Назад"), id="back_to_calendar", state=AdminPanelSG.schedule_view),
            state=AdminPanelSG.schedule_day,
            getter=get_schedule_view_data,
        ),
        *build_broadcast_windows(AdminPanelSG),
    )
