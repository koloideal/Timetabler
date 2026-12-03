import html
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import cast
from zoneinfo import ZoneInfo

from aiogram import F
from aiogram.fsm.state import State, StatesGroup
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram_dialog import Dialog, DialogManager, Window
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.api.entities import ChatEvent
from aiogram_dialog.widgets.kbd import (
    Button,
    ManagedMultiselect,
    Multiselect,
    Row,
    ScrollingGroup,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.services.broadcast import BroadcastService
from timetabler.application.services.group_chat import GroupChatService
from timetabler.application.services.lesson_timing import first_event, now_status
from timetabler.application.services.poller import next_study_day, schedule_today
from timetabler.application.services.study_group import StudyGroupService
from timetabler.application.services.user import UserService
from timetabler.domain.browse import (
    PE_TEACHER_NAME,
    _uniq_sorted,
    day_audiences,
    day_teachers,
    fuzzy_match,
    lessons_for_audience,
    lessons_for_teacher,
    merged_teacher_index,
)
from timetabler.domain.schemas import DaySchedule, ResolvedLesson, User
from timetabler.infrastructure.config.app import AppConfig
from timetabler.infrastructure.config.models import Config
from timetabler.infrastructure.database.dao import (
    FeedbackLinksDAO,
    KnownTeachersDAO,
)
from timetabler.presentation.messages import (
    format_browse_schedule,
    group_messages,
    note_blocks,
    now_status_text,
    with_home_button,
)
from timetabler.presentation.telegram import TelegramNotifier
from timetabler.presentation.user_dialogs.group_setup import (
    GroupSetupSG,
    manageable_chats,
)


NO_SCHEDULE_ALERT = (
    "Расписания на этот день пока нет. "
    "Как только появится — пришлю автоматически, жать ничего не надо."
)


class UserMenuSG(StatesGroup):
    main = State()
    role_pick = State()
    teacher_self = State()
    pick_main = State()
    groups = State()
    browse = State()
    browse_pick = State()
    teachers = State()
    teacher_add = State()
    feedback = State()


def _onboarding(dialog_manager: DialogManager) -> bool:
    start_data = dialog_manager.start_data
    return bool(
        isinstance(start_data, dict) and start_data.get("onboarding")
    ) and not dialog_manager.dialog_data.get("onboarding_done")


def _user_lessons(day: DaySchedule, user: User) -> list[ResolvedLesson]:
    if user.main_group is not None:
        candidates: list[ResolvedLesson] = day.by_group.get(user.main_group, [])
    else:
        group_ids = {int(g) for g in user.groups if g.isdigit()}
        candidates = [l for gid in group_ids for l in day.by_group.get(gid, ())]
    return [
        replace(
            l,
            audience=(
                None if l.kind == "pe"
                else l.audience or day.audiences.get(l.group_id)
            ),
        )
        for l in candidates
        if user.mode_for(l.group_id) == "a"
        or l.subgroup in (None, int(user.mode_for(l.group_id)))
    ]


def _day_btn_label(for_date: date, app_config: AppConfig) -> str:
    """Кнопка следующего учебного дня с честной датой («📅 Пн, 08.12»)."""
    weekday = app_config.weekdays_short[for_date.weekday()]
    return f"📅 {weekday}, {for_date.strftime('%d.%m')}"


def _teacher_lessons(day: DaySchedule, teacher: str) -> list[ResolvedLesson]:
    return [
        replace(
            l,
            audience=(
                None if l.kind == "pe"
                else l.audience or day.audiences.get(l.group_id)
            ),
        )
        for l in lessons_for_teacher(day, teacher)
    ]


def _schedule_lessons(day: DaySchedule, user: User) -> list[ResolvedLesson]:
    group_lessons = _user_lessons(day, user)
    if user.role == "teacher" and user.self_teacher:
        return _uniq_sorted([*_teacher_lessons(day, user.self_teacher), *group_lessons])
    return group_lessons


async def _section_status(
    lessons_fn,
    broadcast_service: BroadcastService,
    app_config: AppConfig,
    tz: ZoneInfo,
    now: datetime,
    viewer_id: int,
) -> str:
    """Текст статуса (сейчас/дальше) для одного источника занятий."""
    now_sec = now.hour * 3600 + now.minute * 60 + now.second
    day = await broadcast_service.day_schedule(now.date(), viewer_id)
    status = now_status(lessons_fn(day), now_sec)
    next_first = None
    next_label = "завтра"
    if status.kind in {"done", "empty"}:
        next_date = next_study_day(now.date())
        next_day = await broadcast_service.day_schedule(next_date, viewer_id)
        next_first = first_event(lessons_fn(next_day))
        if next_date != now.date() + timedelta(days=1):
            next_label = (
                f"{app_config.weekdays_full[next_date.weekday()]} "
                f"{next_date.strftime('%d.%m')}"
            )
    return now_status_text(status, next_first, next_label)


async def _now_info(
    user: User | None,
    broadcast_service: BroadcastService,
    app_config: AppConfig,
) -> str:
    if user is None:
        return ""
    is_teacher = user.role == "teacher" and user.self_teacher
    if not is_teacher and not user.groups and user.main_group is None:
        return ""
    tz = ZoneInfo(app_config.revisions.update_timezone)
    now = datetime.now(tz)

    if not is_teacher:
        return await _section_status(
            lambda day: _user_lessons(day, user),
            broadcast_service, app_config, tz, now, user.user_id,
        )

    sections = []
    own = await _section_status(
        lambda day: _teacher_lessons(day, user.self_teacher or ""),
        broadcast_service, app_config, tz, now, user.user_id,
    )
    sections.append(f"👤 <b>Ваши занятия</b>\n{own}")
    if user.groups or user.main_group is not None:
        group_part = await _section_status(
            lambda day: _user_lessons(day, user),
            broadcast_service, app_config, tz, now, user.user_id,
        )
        if user.main_group is not None:
            label = f"⭐ <b>Курируемая {user.main_group}</b>"
        else:
            label = "👀 <b>Наблюдаемые группы</b>"
        sections.append(f"{label}\n{group_part}")
    return "\n\n".join(sections)


@inject
async def get_user_menu_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserService],
    study_group_service: FromDishka[StudyGroupService],
    broadcast_service: FromDishka[BroadcastService],
    app_config: FromDishka[AppConfig],
    **kwargs: object,
) -> dict[str, object]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await user_service.get_by_id(event_from_user.id) if event_from_user else None
    main = str(user.main_group) if user and user.main_group is not None else None
    subscribed = {
        g for g in (user.groups if user else ()) if g != main
    }
    aliases = {
        str(g.group_id): g.alias
        for g in await study_group_service.list_groups()
    }
    labels = [
        f"{g} — <i>{aliases[g]}</i>" if aliases.get(g) else g
        for g in sorted(subscribed, key=lambda x: (not x.isdigit(), int(x) if x.isdigit() else x))
    ]
    is_teacher = user is not None and user.role == "teacher"
    if is_teacher and user is not None and user.self_teacher:
        main_label = user.self_teacher
    else:
        main_label = (
            f"{main} — <i>{aliases[main]}</i>" if main and aliases.get(main)
            else main or "не выбрана"
        )
    enabled = user.notifications_enabled if user else True
    pin_enabled = user.pin_enabled if user else False
    now_info = await _now_info(user, broadcast_service, app_config)
    today = schedule_today(app_config.revisions.update_timezone)
    next_date = next_study_day(today)
    curator_block = ""
    if is_teacher and main:
        curator_label = (
            f"{main} — <i>{aliases[main]}</i>" if aliases.get(main) else main
        )
        curator_block = f"\n⭐ <b>Курируемая:</b> {curator_label}"
    return {
        "main_group_label": main_label,
        "curator_block": curator_block,
        "self_label": "👤 <b>Вы:</b>" if is_teacher else "⭐ <b>Моя группа:</b>",
        "watched_block": (
            f"\n\n👀 <b>Наблюдаю:</b> {', '.join(labels)}" if labels else ""
        ),
        "tomorrow_btn": _day_btn_label(next_date, app_config),
        "notifications_btn": (
            "🔔 Рассылка со звуком" if enabled else "🔕 Рассылка без звука"
        ),
        "pin_btn": "✅ Закреп 📌" if pin_enabled else "❌ Закреп 📌",
        "now_block": f"\n\n{now_info}" if now_info else "",
    }


@inject
async def on_toggle_notifications(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
) -> None:
    user = await user_service.get_by_id(call.from_user.id)
    enabled = not (user.notifications_enabled if user else True)
    await user_service.set_notifications(call.from_user.id, enabled)
    await call.answer(
        "🔔 Обновления расписания — со звуком"
        if enabled
        else "🔕 Обновления приходят без звука"
    )


async def _send_view_messages(
    call: CallbackQuery,
    manager: DialogManager,
    notifier: TelegramNotifier,
    views: list[tuple[list, InlineKeyboardMarkup | None]],
    key: str,
) -> None:
    """Шлёт просмотр расписания отдельными сообщениями с кнопкой «Меню»;
    прошлые view-сообщения ТОГО ЖЕ ключа удаляет — другие даты/группы
    остаются для сравнения."""
    raw = manager.dialog_data.get("view_msg_ids")
    views_map: dict[str, list[int]] = raw if isinstance(raw, dict) else {}
    manager.dialog_data["view_msg_ids"] = views_map
    stale = list(raw) if isinstance(raw, list) else views_map.pop(key, [])
    if call.bot is not None:
        for mid in stale:
            try:
                await call.bot.delete_message(call.from_user.id, mid)
            except TelegramAPIError:
                pass
    sent: list[int] = []
    for blocks, markup in views:
        msg = await notifier.send_rich_message(
            call.from_user.id, blocks, with_home_button(markup)
        )
        sent.append(msg.message_id)
    views_map[key] = sent


async def _show_schedule(
    call: CallbackQuery,
    manager: DialogManager,
    for_date: date,
    user_service: UserService,
    broadcast_service: BroadcastService,
    notifier: TelegramNotifier,
    app_config: AppConfig,
) -> None:
    user = await user_service.get_by_id(call.from_user.id)
    is_teacher = (
        user is not None and user.role == "teacher" and user.self_teacher
    )
    if user is None or (not user.groups and user.main_group is None and not is_teacher):
        await call.answer("❌ Сначала настройте подписки в меню", show_alert=True)
        return
    groups = list(user.groups)
    if user.main_group is not None:
        groups = [str(user.main_group)] + [
            g for g in groups if g != str(user.main_group)
        ]
    day = await broadcast_service.day_schedule(for_date, call.from_user.id)
    messages = [
        msg
        for g in groups
        for msg in group_messages(
            day, for_date, [g], app_config,
            mode=user.mode_for(int(g)) if g.isdigit() else "a",
            is_compact=True,
        )
    ]
    teacher_lessons = (
        lessons_for_teacher(day, user.self_teacher)
        if is_teacher and user is not None and user.self_teacher
        else []
    )
    if not messages and not teacher_lessons:
        if is_teacher and day.by_group:
            await call.answer(
                f"👤 У {user.self_teacher} нет занятий на эту дату",
                show_alert=True,
            )
        else:
            await call.answer(NO_SCHEDULE_ALERT, show_alert=True)
        return
    views: list[tuple[list, InlineKeyboardMarkup | None]] = []
    if teacher_lessons and user is not None and user.self_teacher:
        blocks = format_browse_schedule(
            "teacher", user.self_teacher, for_date, teacher_lessons, day, app_config
        )
        if day.updated_label:
            blocks = blocks + note_blocks(day.updated_label)
        views.append((blocks, None))
    for blocks, markup in messages:
        if day.updated_label:
            blocks = blocks + note_blocks(day.updated_label)
        views.append((blocks, markup))
    await _send_view_messages(
        call, manager, notifier, views, f"sched:{for_date.isoformat()}"
    )
    await call.answer()


@inject
async def on_show_today(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
    broadcast_service: FromDishka[BroadcastService],
    notifier: FromDishka[TelegramNotifier],
    app_config: FromDishka[AppConfig],
) -> None:
    await _show_schedule(
        call, manager, schedule_today(app_config.revisions.update_timezone),
        user_service, broadcast_service, notifier, app_config,
    )


@inject
async def on_show_tomorrow(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
    broadcast_service: FromDishka[BroadcastService],
    notifier: FromDishka[TelegramNotifier],
    app_config: FromDishka[AppConfig],
) -> None:
    await _show_schedule(
        call, manager,
        next_study_day(schedule_today(app_config.revisions.update_timezone)),
        user_service, broadcast_service, notifier, app_config,
    )


@inject
async def on_my_chats(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
) -> None:
    if call.bot is None:
        return
    chats = await manageable_chats(
        call.bot, group_chat_service, call.from_user.id, force=True
    )
    if len(chats) == 1:
        chat = chats[0]
        state = (
            GroupSetupSG.settings
            if chat.study_groups
            else GroupSetupSG.pick_groups
        )
        await manager.start(state, data={"chat_id": chat.chat_id})
    else:
        await manager.start(GroupSetupSG.chats_list)


@inject
async def get_pick_main_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserService],
    study_group_service: FromDishka[StudyGroupService],
    **kwargs: object,
) -> dict[str, object]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await user_service.get_by_id(event_from_user.id) if event_from_user else None
    groups = await study_group_service.list_groups()
    onboarding = _onboarding(dialog_manager)
    return {
        "groups": [(g.group_id, str(g.group_id)) for g in groups],
        "has_groups": bool(groups),
        "has_main": (
            dialog_manager.dialog_data.get("pending_main") is not None
            if onboarding
            else user is not None and user.main_group is not None
        ),
        "onboarding": onboarding,
        "teacher_onboarding": (
            onboarding
            and dialog_manager.dialog_data.get("pending_role") == "teacher"
        ),
    }


@inject
async def on_main_group_picked(
    call: CallbackQuery,
    widget: Select,
    manager: DialogManager,
    item_id: str,
    user_service: FromDishka[UserService],
    broadcast_service: FromDishka[BroadcastService],
    notifier: FromDishka[TelegramNotifier],
) -> None:
    if _onboarding(manager):
        manager.dialog_data["pending_main"] = int(item_id)
        await _finish_onboarding(call, manager, user_service, notifier)
        await manager.switch_to(UserMenuSG.main)
        return
    before = await user_service.get_by_id(call.from_user.id)
    if (
        before is not None
        and before.main_group is not None
        and before.main_group != int(item_id)
    ):
        await broadcast_service.drop_user_group_messages(
            call.from_user.id, before.main_group
        )
    await user_service.set_main_group(call.from_user.id, int(item_id))
    await call.answer(f"⭐ Ваша группа — {item_id}")
    await manager.switch_to(UserMenuSG.groups)


@inject
async def on_main_group_cleared(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
    broadcast_service: FromDishka[BroadcastService],
) -> None:
    if _onboarding(manager):
        manager.dialog_data.pop("pending_main", None)
        await call.answer("⭐ Своя группа убрана")
        return
    before = await user_service.get_by_id(call.from_user.id)
    if before is not None and before.main_group is not None:
        await broadcast_service.drop_user_group_messages(
            call.from_user.id, before.main_group
        )
    await user_service.set_main_group(call.from_user.id, None)
    await call.answer("⭐ Своя группа убрана")
    await manager.switch_to(UserMenuSG.groups)


@inject
async def get_user_groups_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserService],
    study_group_service: FromDishka[StudyGroupService],
    **kwargs: object,
) -> dict[str, object]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await user_service.get_by_id(event_from_user.id) if event_from_user else None
    onboarding = _onboarding(dialog_manager)
    if onboarding:
        pending_main = dialog_manager.dialog_data.get("pending_main")
        main = str(pending_main) if pending_main is not None else None
        subscribed = set(dialog_manager.dialog_data.get("pending_groups", ()))
    else:
        main = str(user.main_group) if user and user.main_group is not None else None
        subscribed = set(user.groups) if user else set()

    groups = await study_group_service.list_groups()
    items = [g for g in groups if str(g.group_id) != main]
    widget = cast(
        ManagedMultiselect[str], dialog_manager.find("groups_ms")
    )
    widget.widget.set_widget_data(
        dialog_manager,
        [str(g.group_id) for g in items if str(g.group_id) in subscribed],
    )

    return {
        "groups": [(str(g.group_id), str(g.group_id)) for g in items],
        "has_groups": bool(groups),
        "main_btn": (
            f"⭐ Моя группа: {main}" if main else "⭐ Выбрать свою группу"
        ),
        "onboarding": onboarding,
    }


@inject
async def on_group_toggled(
    event: ChatEvent,
    widget: ManagedMultiselect[str],
    manager: DialogManager,
    item_id: str,
    user_service: FromDishka[UserService],
    broadcast_service: FromDishka[BroadcastService],
) -> None:
    checked = widget.is_checked(item_id)
    if _onboarding(manager):
        pending = set(manager.dialog_data.get("pending_groups", ()))
        pending.discard(item_id)
        if checked:
            pending.add(item_id)
        manager.dialog_data["pending_groups"] = sorted(pending)
        return
    event_from_user = manager.middleware_data.get("event_from_user")
    if event_from_user is None:
        return
    if not checked:
        await broadcast_service.drop_user_group_messages(
            event_from_user.id, int(item_id)
        )
    await user_service.set_group_membership(event_from_user.id, int(item_id), checked)


async def _finish_onboarding(
    call: CallbackQuery,
    manager: DialogManager,
    user_service: UserService,
    notifier: TelegramNotifier,
) -> None:
    user = await user_service.complete_onboarding(
        call.from_user.id,
        call.from_user.username,
        main_group=manager.dialog_data.get("pending_main"),
        groups=manager.dialog_data.get("pending_groups", []),
        role=manager.dialog_data.get("pending_role") or "student",
        self_teacher=manager.dialog_data.get("pending_self_teacher"),
    )
    if user is not None:
        await notifier.notify_new_user(user)
    manager.dialog_data["onboarding_done"] = True


@inject
async def on_pick_main_done(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    study_group_service: FromDishka[StudyGroupService],
    user_service: FromDishka[UserService],
    notifier: FromDishka[TelegramNotifier],
) -> None:
    if not _onboarding(manager):
        await manager.switch_to(UserMenuSG.groups)
        return
    if (
        manager.dialog_data.get("pending_role") != "teacher"
        and manager.dialog_data.get("pending_main") is None
        and await study_group_service.list_groups()
    ):
        await call.answer(
            "⭐ Сначала выберите свою группу", show_alert=True
        )
        return
    await _finish_onboarding(call, manager, user_service, notifier)
    await manager.switch_to(UserMenuSG.main)


@inject
async def on_groups_done(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
    study_group_service: FromDishka[StudyGroupService],
    notifier: FromDishka[TelegramNotifier],
) -> None:
    if _onboarding(manager):
        if (
            manager.dialog_data.get("pending_main") is None
            and manager.dialog_data.get("pending_role") != "teacher"
            and await study_group_service.list_groups()
        ):
            await call.answer(
                "⭐ Сначала выберите свою группу", show_alert=True
            )
            await manager.switch_to(UserMenuSG.pick_main)
            return
        await _finish_onboarding(call, manager, user_service, notifier)
    await manager.switch_to(UserMenuSG.main)


@inject
async def get_teachers_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserService],
    **kwargs: object,
) -> dict[str, object]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await user_service.get_by_id(event_from_user.id) if event_from_user else None
    teachers = sorted(user.teachers, key=str.lower) if user else []
    is_teacher_role = user is not None and user.role == "teacher"
    if user is not None and user.self_teacher:
        self_label = f"👤 Я — {user.self_teacher} (сменить)"
    elif is_teacher_role:
        self_label = "👤 Указать свою фамилию"
    else:
        self_label = "👤 Я — преподаватель"
    return {
        "teachers": [(t, t) for t in teachers],
        "has_teachers": bool(teachers),
        "self_teacher_label": self_label,
    }


async def _teacher_index(
    broadcast_service: BroadcastService,
    teachers_dao: KnownTeachersDAO,
    app_config: AppConfig,
) -> list[str]:
    today = schedule_today(app_config.revisions.update_timezone)
    names: set[str] = set()
    for for_date in (today, next_study_day(today)):
        day = await broadcast_service.day_schedule(for_date)
        names.update(day_teachers(day))
    directory = await teachers_dao.list_names()
    merged = merged_teacher_index(
        names, directory, app_config.grid.absent_teacher_values
    )
    return [
        PE_TEACHER_NAME,
        *(t for t in merged if t != PE_TEACHER_NAME),
    ]


@inject
async def on_teacher_remove(
    call: CallbackQuery,
    widget: Select,
    manager: DialogManager,
    item_id: str,
    user_service: FromDishka[UserService],
) -> None:
    await user_service.set_teacher_membership(call.from_user.id, item_id, False)
    await call.answer(f"➖ {item_id} убран из подписок")


@inject
async def get_teacher_add_data(
    dialog_manager: DialogManager,
    broadcast_service: FromDishka[BroadcastService],
    teachers_dao: FromDishka[KnownTeachersDAO],
    user_service: FromDishka[UserService],
    app_config: FromDishka[AppConfig],
    **kwargs: object,
) -> dict[str, object]:
    query = str(dialog_manager.dialog_data.get("teacher_query") or "")
    index = await _teacher_index(broadcast_service, teachers_dao, app_config)
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await user_service.get_by_id(event_from_user.id) if event_from_user else None
    subscribed = set(user.teachers) if user else set()
    candidates = [
        t for t in index
        if t not in subscribed and (user is None or t != user.self_teacher)
    ]
    if query:
        candidates = fuzzy_match(query, candidates)
    elif len(candidates) > 30:
        candidates = []
    return {
        "candidates": [(t, t) for t in candidates],
        "has_candidates": bool(candidates),
        "query": query,
        "query_safe": html.escape(query),
        "has_index": bool(index),
        "no_matches": bool(query) and not candidates and bool(index),
    }


async def on_teacher_query_input(
    message: ChatEvent,
    widget: MessageInput,
    manager: DialogManager,
) -> None:
    text = (getattr(message, "text", None) or "").strip()
    manager.dialog_data["teacher_query"] = text or None


@inject
async def on_teacher_pick(
    call: CallbackQuery,
    widget: Select,
    manager: DialogManager,
    item_id: str,
    user_service: FromDishka[UserService],
) -> None:
    await user_service.set_teacher_membership(call.from_user.id, item_id, True)
    await call.answer(f"✅ Подписка на {item_id}")
    manager.dialog_data.pop("teacher_query", None)
    await manager.switch_to(UserMenuSG.teachers)


@inject
async def on_feedback_input(
    message: ChatEvent,
    widget: MessageInput,
    manager: DialogManager,
    user_service: FromDishka[UserService],
    notifier: FromDishka[TelegramNotifier],
    config: FromDishka[Config],
    feedback_dao: FromDishka[FeedbackLinksDAO],
) -> None:
    if not isinstance(message, Message):
        return
    sender = message.from_user
    if sender is None:
        return
    user = await user_service.get_by_id(sender.id)
    username = f"@{sender.username}" if sender.username else "—"
    groups = ", ".join(user.groups) if user and user.groups else "—"
    teachers = ", ".join(user.teachers) if user and user.teachers else "—"
    role_label = (
        "преподаватель" if user is not None and user.role == "teacher"
        else "учащийся" if user is not None and user.role == "student"
        else "—"
    )
    header = (
        "✉️ <b>Обратная связь</b>\n\n"
        f"<b>От:</b> {username} (id <code>{sender.id}</code>)\n"
        f"<b>Роль:</b> {role_label}\n"
        f"<b>Группы:</b> {groups}\n"
        f"<b>Преподаватели:</b> {teachers}\n\n"
        "<i>Ответьте reply на это сообщение — пользователь получит ваш ответ.</i>"
    )
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="🔴 Забанить", callback_data=f"fb:ban:{sender.id}"
            )]
        ]
    )
    try:
        copied = await message.copy_to(config.bot.creator_id)
        remember_feedback(copied.message_id, sender.id, message.message_id)
        await feedback_dao.add(copied.message_id, sender.id, message.message_id)
        await notifier.notify_creator(
            header, reply_markup=markup, reply_to_message_id=copied.message_id
        )
    except TelegramAPIError:
        await message.answer("❌ Не удалось отправить — попробуйте позже.")
        return
    await message.answer("✅ Сообщение отправлено автору. Спасибо!")
    await manager.switch_to(UserMenuSG.main)


_feedback_map: dict[int, tuple[int, int | None]] = {}
_FEEDBACK_ID_RE = re.compile(r"\(id (\d+)\)")


def remember_feedback(
    copy_message_id: int, user_id: int, original_message_id: int | None = None
) -> None:
    if len(_feedback_map) > 500:
        _feedback_map.clear()
    _feedback_map[copy_message_id] = (user_id, original_message_id)


def feedback_sender(copy_message_id: int) -> int | None:
    entry = _feedback_map.get(copy_message_id)
    return entry[0] if entry else None


def feedback_original(copy_message_id: int) -> int | None:
    entry = _feedback_map.get(copy_message_id)
    return entry[1] if entry else None


def resolve_feedback_target(replied: Message) -> int | None:
    """Кому адресован ответ на фидбек: по копии (память) или по id в хедере
    (переживает рестарт бота)."""
    if (entry := _feedback_map.get(replied.message_id)) is not None:
        return entry[0]
    text = replied.text or ""
    if "Обратная связь" in text and (m := _FEEDBACK_ID_RE.search(text)):
        return int(m.group(1))
    return None


_BROWSE_KINDS = {
    "teacher": "👤 Преподаватель",
    "audience": "🚪 Аудитория",
    "group": "🎓 Группа",
}


async def _browse_kind_click(
    manager: DialogManager, kind: str
) -> None:
    manager.dialog_data["browse_kind"] = kind
    manager.dialog_data.pop("browse_query", None)
    manager.dialog_data.pop("browse_date", None)
    await manager.switch_to(UserMenuSG.browse_pick)


async def on_browse_teacher(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    await _browse_kind_click(manager, "teacher")


async def on_browse_audience(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    await _browse_kind_click(manager, "audience")


async def on_browse_group(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    await _browse_kind_click(manager, "group")


@inject
async def on_browse_day_today(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    app_config: FromDishka[AppConfig],
) -> None:
    manager.dialog_data["browse_date"] = schedule_today(
        app_config.revisions.update_timezone
    ).isoformat()
    manager.dialog_data.pop("browse_query", None)
    await call.answer()


@inject
async def on_browse_day_next(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    broadcast_service: FromDishka[BroadcastService],
    app_config: FromDishka[AppConfig],
) -> None:
    next_date = next_study_day(
        schedule_today(app_config.revisions.update_timezone)
    )
    day = await broadcast_service.day_schedule(next_date, call.from_user.id)
    if not day.by_group:
        await call.answer(
            f"На {next_date.strftime('%d.%m')} расписания пока нет",
            show_alert=True,
        )
        return
    manager.dialog_data["browse_date"] = next_date.isoformat()
    manager.dialog_data.pop("browse_query", None)
    await call.answer()


def _browse_context(manager: DialogManager, today: date) -> tuple[str, date]:
    kind = str(manager.dialog_data.get("browse_kind", "teacher"))
    raw = manager.dialog_data.get("browse_date")
    return kind, date.fromisoformat(str(raw)) if raw else today


@inject
async def get_browse_pick_data(
    dialog_manager: DialogManager,
    broadcast_service: FromDishka[BroadcastService],
    app_config: FromDishka[AppConfig],
    **kwargs: object,
) -> dict[str, object]:
    today = schedule_today(app_config.revisions.update_timezone)
    kind, for_date = _browse_context(dialog_manager, today)
    viewer = dialog_manager.middleware_data.get("event_from_user")
    day = await broadcast_service.day_schedule(for_date, viewer.id if viewer else None)
    if kind == "teacher":
        entities = day_teachers(day)
    elif kind == "audience":
        entities = day_audiences(day)
    else:
        entities = [str(g) for g in sorted(day.by_group)]
    query = str(dialog_manager.dialog_data.get("browse_query") or "")
    total = len(entities)
    if query and entities:
        entities = fuzzy_match(query, entities)
    weekday = app_config.weekdays_short[for_date.weekday()]
    next_date = next_study_day(today)
    return {
        "title": (
            f"{_BROWSE_KINDS.get(kind, kind)} · "
            f"{for_date.strftime('%d.%m.%Y')} ({weekday})"
        ),
        "entities": [(e, e) for e in entities],
        "has_entities": bool(entities),
        "has_query": bool(query),
        "query_safe": html.escape(query),
        "no_matches": bool(query) and not entities and total > 0,
        "is_teacher": kind == "teacher",
        "is_group": kind == "group",
        "today_btn": (
            f"{'🟢' if for_date == today else '⚪'} 📅 Сегодня"
        ),
        "next_btn": (
            f"{'🟢' if for_date == next_date else '⚪'} "
            f"{_day_btn_label(next_date, app_config)}"
        ),
    }


async def on_browse_query_input(
    message: ChatEvent,
    widget: MessageInput,
    manager: DialogManager,
) -> None:
    text = (getattr(message, "text", None) or "").strip()
    manager.dialog_data["browse_query"] = text or None


async def on_browse_query_reset(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    manager.dialog_data.pop("browse_query", None)
    await call.answer()


@inject
async def on_browse_entity(
    call: CallbackQuery,
    widget: Select,
    manager: DialogManager,
    item_id: str,
    broadcast_service: FromDishka[BroadcastService],
    notifier: FromDishka[TelegramNotifier],
    app_config: FromDishka[AppConfig],
) -> None:
    kind, for_date = _browse_context(
        manager, schedule_today(app_config.revisions.update_timezone)
    )
    day = await broadcast_service.day_schedule(for_date, call.from_user.id)
    if kind == "group":
        messages = group_messages(
            day, for_date, [item_id], app_config, mode="a", is_compact=True
        )
        if not messages:
            await call.answer(NO_SCHEDULE_ALERT, show_alert=True)
            return
        views: list[tuple[list, InlineKeyboardMarkup | None]] = [
            (
                blocks + note_blocks(day.updated_label) if day.updated_label else blocks,
                markup,
            )
            for blocks, markup in messages
        ]
        await _send_view_messages(
            call, manager, notifier, views,
            f"browse:{for_date.isoformat()}:{kind}:{item_id}",
        )
        await call.answer()
        return
    lessons = (
        lessons_for_teacher(day, item_id)
        if kind == "teacher"
        else lessons_for_audience(day, item_id)
    )
    if not lessons:
        await call.answer("❌ Нет занятий", show_alert=True)
        return
    blocks = format_browse_schedule(
        kind, item_id, for_date, lessons, day, app_config
    )
    if day.updated_label:
        blocks = blocks + note_blocks(day.updated_label)
    await _send_view_messages(
        call, manager, notifier, [(blocks, None)],
        f"browse:{for_date.isoformat()}:{kind}:{item_id}",
    )
    await call.answer()


@inject
async def on_role_student(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
) -> None:
    manager.dialog_data["pending_role"] = "student"
    await manager.switch_to(UserMenuSG.pick_main)


@inject
async def on_role_teacher(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
) -> None:
    manager.dialog_data["pending_role"] = "teacher"
    await manager.switch_to(UserMenuSG.teacher_self)


@inject
async def get_teacher_self_data(
    dialog_manager: DialogManager,
    broadcast_service: FromDishka[BroadcastService],
    teachers_dao: FromDishka[KnownTeachersDAO],
    app_config: FromDishka[AppConfig],
    **kwargs: object,
) -> dict[str, object]:
    query = str(dialog_manager.dialog_data.get("self_query") or "")
    index = await _teacher_index(broadcast_service, teachers_dao, app_config)
    matched = fuzzy_match(query, index) if query else index
    candidates = [t for t in matched if t != PE_TEACHER_NAME]
    return {
        "candidates": [(t, t) for t in candidates],
        "has_candidates": bool(candidates),
        "has_index": bool(index),
        "pe_label": PE_TEACHER_NAME,
        "onboarding": _onboarding(dialog_manager),
    }


async def on_self_query_input(
    message: ChatEvent,
    widget: MessageInput,
    manager: DialogManager,
) -> None:
    text = (getattr(message, "text", None) or "").strip()
    manager.dialog_data["self_query"] = text or None


async def _apply_self_teacher(
    call: CallbackQuery,
    manager: DialogManager,
    user_service: UserService,
    name: str,
) -> None:
    if _onboarding(manager):
        manager.dialog_data["pending_self_teacher"] = name
        manager.dialog_data["pending_role"] = "teacher"
        await call.answer(f"👤 Вы — {name}")
        await manager.switch_to(UserMenuSG.pick_main)
        return
    await user_service.set_self_teacher(call.from_user.id, name)
    await user_service.set_role(call.from_user.id, "teacher")
    await call.answer(f"👤 Вы — {name}")
    manager.dialog_data.pop("self_query", None)
    await manager.switch_to(UserMenuSG.teachers)


@inject
async def on_self_teacher_pick(
    call: CallbackQuery,
    widget: Select,
    manager: DialogManager,
    item_id: str,
    user_service: FromDishka[UserService],
) -> None:
    await _apply_self_teacher(call, manager, user_service, item_id)


@inject
async def on_self_pe_pick(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
) -> None:
    await _apply_self_teacher(call, manager, user_service, PE_TEACHER_NAME)


@inject
async def on_self_teacher_clear(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserService],
) -> None:
    await user_service.set_self_teacher(call.from_user.id, None)
    await call.answer("👤 Фамилия убрана")


def build_user_menu_dialog() -> Dialog:
    return Dialog(
        Window(
            Const(
                "<b>👋 Добро пожаловать!</b>\n\n"
                "Я присылаю расписание НГАЭК и обновления при изменениях.\n\n"
                "<b>Кто вы?</b>"
            ),
            Button(
                Const("🎓 Учащийся"),
                id="role_student",
                on_click=on_role_student,
            ),
            Button(
                Const("👤 Преподаватель"),
                id="role_teacher",
                on_click=on_role_teacher,
            ),
            state=UserMenuSG.role_pick,
        ),
        Window(
            Format(
                "<b>👤 Ваша фамилия</b>\n\n"
                "Выберите себя кнопкой или <b>напечатайте фамилию</b> — отфильтрую список.\n"
                "<i>Фамилии берутся из расписания, опечатка в одну букву не страшна.</i>",
                when=F["has_index"],
            ),
            Const(
                "<b>👤 Ваша фамилия</b>\n\n"
                "Расписание ещё не загружено — попробуйте позже.",
                when=~F["has_index"],
            ),
            Button(
                Format("{pe_label}"),
                id="pe_self_btn",
                on_click=on_self_pe_pick,
            ),
            ScrollingGroup(
                Select(
                    Format("{item[1]}"),
                    id="self_teacher_sel",
                    item_id_getter=lambda x: x[0],
                    items="candidates",
                    on_click=on_self_teacher_pick,
                ),
                id="self_teacher_scroll",
                width=2,
                height=7,
                hide_on_single_page=True,
                when=F["has_candidates"],
            ),
            SwitchTo(
                Const("◀️ Назад"),
                id="self_back_role",
                state=UserMenuSG.role_pick,
                when=F["onboarding"],
            ),
            SwitchTo(
                Const("◀️ Назад"),
                id="self_back",
                state=UserMenuSG.teachers,
                when=~F["onboarding"],
            ),
            MessageInput(on_self_query_input),
            state=UserMenuSG.teacher_self,
            getter=get_teacher_self_data,
        ),
        Window(
            Format(
                "<b>📅 Timetabler</b>\n\n\n"
                "{self_label} {main_group_label}"
                "{curator_block}{watched_block}"
                "{now_block}"
            ),
            Const("\n\n<i>powered by <b>kolo</b></i>"),
            Row(
                Button(Const("📅 Сегодня"), id="u_sched_today", on_click=on_show_today),
                Button(Format("{tomorrow_btn}"), id="u_sched_tomorrow", on_click=on_show_tomorrow),
            ),
            SwitchTo(Const("🔍 Поиск по расписанию"), id="u_browse", state=UserMenuSG.browse),
            Row(
                SwitchTo(Const("🎓 Подписки"), id="u_groups", state=UserMenuSG.groups),
                SwitchTo(Const("👤 Преподаватели"), id="u_teachers", state=UserMenuSG.teachers),
            ),
            Row(
                Button(Const("💬 Чаты"), id="u_chats", on_click=on_my_chats),
                SwitchTo(Const("✉️ Обратная связь"), id="u_feedback", state=UserMenuSG.feedback),
            ),
            Button(Format("{notifications_btn}"), id="u_notify", on_click=on_toggle_notifications),
            state=UserMenuSG.main,
            getter=get_user_menu_data,
        ),
        Window(
            Const(
                "<b>⭐ Курируемая группа</b>\n\n"
                "Если вы куратор — выберите курируемую группу, её занятия "
                "попадут в подсказки. Можно пропустить:",
                when=F["has_groups"] & F["teacher_onboarding"],
            ),
            Const(
                "<b>⭐ Моя группа</b>\n\n"
                "Выберите свою учебную группу — по ней считаются подсказки "
                "(какая пара идёт и что дальше):",
                when=F["has_groups"] & ~F["teacher_onboarding"],
            ),
            Const(
                "<b>⭐ Моя группа</b>\n\n"
                "Расписание ещё не загружено — групп нет. Попробуйте позже.",
                when=~F["has_groups"],
            ),
            ScrollingGroup(
                Select(
                    Format("{item[1]}"),
                    id="main_group_sel",
                    item_id_getter=lambda x: str(x[0]),
                    items="groups",
                    on_click=on_main_group_picked,
                ),
                id="main_group_scroll",
                width=3,
                height=8,
                hide_on_single_page=True,
                when=F["has_groups"],
            ),
            Button(
                Const("✖️ Убрать мою группу"),
                id="main_group_clear",
                on_click=on_main_group_cleared,
                when=F["has_main"] & ~F["onboarding"],
            ),
            Button(
                Const("➡️ Пропустить"),
                id="main_next",
                on_click=on_pick_main_done,
                when=F["onboarding"] & F["teacher_onboarding"],
            ),
            Button(
                Const("◀️ Назад"),
                id="main_back",
                on_click=on_pick_main_done,
                when=~F["onboarding"],
            ),
            state=UserMenuSG.pick_main,
            getter=get_pick_main_data,
        ),
        Window(
            Const(
                "<b>👀 Наблюдаемые группы</b>\n\n"
                "Отметьте дополнительные группы — по ним тоже будет "
                "приходить расписание:",
                when=F["has_groups"],
            ),
            Const(
                "<b>👀 Наблюдаемые группы</b>\n\n"
                "Расписание ещё не загружено — групп нет. Попробуйте позже.",
                when=~F["has_groups"],
            ),
            ScrollingGroup(
                Multiselect(
                    Format("✅ {item[0]}"),
                    Format("⬜ {item[0]}"),
                    id="groups_ms",
                    item_id_getter=lambda x: x[1],
                    items="groups",
                    type_factory=str,
                    on_state_changed=on_group_toggled,
                ),
                id="groups_scroll",
                width=3,
                height=7,
                hide_on_single_page=True,
                when=F["has_groups"],
            ),
            SwitchTo(Format("{main_btn}"), id="u_pick_main", state=UserMenuSG.pick_main),
            Button(
                Const("▶️ Продолжить"),
                id="u_groups_continue",
                on_click=on_groups_done,
                when=F["onboarding"],
            ),
            Button(
                Const("◀️ Назад"),
                id="u_groups_back",
                on_click=on_groups_done,
                when=~F["onboarding"],
            ),
            state=UserMenuSG.groups,
            getter=get_user_groups_data,
        ),
        Window(
            Format(
                "<b>👤 Мои преподаватели</b>\n\n"
                "Вы подписаны на преподавателей — при изменении их занятий "
                "вам приходит их расписание.\n\n"
                "Нажмите на преподавателя, чтобы отписаться.",
                when=F["has_teachers"],
            ),
            Const(
                "<b>👤 Мои преподаватели</b>\n\n"
                "Подписки на преподавателей — при изменении их занятий "
                "вам придёт их расписание. Пока подписок нет.",
                when=~F["has_teachers"],
            ),
            ScrollingGroup(
                Select(
                    Format("{item[1]}"),
                    id="teachers_sel",
                    item_id_getter=lambda x: x[0],
                    items="teachers",
                    on_click=on_teacher_remove,
                ),
                id="teachers_scroll",
                width=1,
                height=6,
                hide_on_single_page=True,
                when=F["has_teachers"],
            ),
            SwitchTo(Const("➕ Добавить"), id="teacher_add_btn", state=UserMenuSG.teacher_add),
            SwitchTo(
                Format("{self_teacher_label}"),
                id="self_teacher_btn",
                state=UserMenuSG.teacher_self,
            ),
            SwitchTo(Const("◀️ Назад"), id="teachers_back", state=UserMenuSG.main),
            state=UserMenuSG.teachers,
            getter=get_teachers_data,
        ),
        Window(
            Format(
                "<b>➕ Подписка на преподавателя</b>\n\n"
                "💬 <b>Напечатайте фамилию</b> — покажу совпадения кнопками.\n"
                "<i>Опечатка в одну букву не страшна.</i>",
                when=F["has_index"],
            ),
            Const(
                "<b>➕ Подписка на преподавателя</b>\n\n"
                "Расписание ещё не загружено — преподавателей нет. Попробуйте позже.",
                when=~F["has_index"],
            ),
            Format(
                "\n\nПо запросу «{query_safe}» никого не нашлось.",
                when=F["no_matches"],
            ),
            ScrollingGroup(
                Select(
                    Format("{item[1]}"),
                    id="teacher_candidates",
                    item_id_getter=lambda x: x[0],
                    items="candidates",
                    on_click=on_teacher_pick,
                ),
                id="teacher_cand_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
                when=F["has_candidates"],
            ),
            SwitchTo(Const("◀️ Назад"), id="teacher_add_back", state=UserMenuSG.teachers),
            MessageInput(on_teacher_query_input),
            state=UserMenuSG.teacher_add,
            getter=get_teacher_add_data,
        ),
        Window(
            Const(
                "<b>✉️ Обратная связь</b>\n\n"
                "💬 <b>Напишите сообщение автору бота</b> — предложение, "
                "ошибка в расписании, вопрос. Текст, фото, файл — что угодно.\n\n"
                "<i>Сообщение уйдёт автору напрямую.</i>"
            ),
            MessageInput(on_feedback_input),
            SwitchTo(Const("◀️ Назад"), id="feedback_back", state=UserMenuSG.main),
            state=UserMenuSG.feedback,
        ),
        Window(
            Const(
                "<b>🔍 Поиск по расписанию</b>\n\n"
                "Покажу занятия за выбранный день — по группе, "
                "преподавателю или аудитории:"
            ),
            Button(
                Const("🎓 Группа"),
                id="br_group",
                on_click=on_browse_group,
            ),
            Button(
                Const("👤 Преподаватель"),
                id="br_teacher",
                on_click=on_browse_teacher,
            ),
            Button(
                Const("🚪 Аудитория"),
                id="br_audience",
                on_click=on_browse_audience,
            ),
            SwitchTo(Const("◀️ Назад"), id="br_back", state=UserMenuSG.main),
            state=UserMenuSG.browse,
        ),
        Window(
            Format("<b>🔍 {title}</b>\n\n<i>Можно просто напечатать фамилию или номер — отфильтрую кнопки.</i>", when=F["has_entities"]),
            Format(
                "<b>🔍 {title}</b>\n\nПо запросу «{query_safe}» никого не нашлось.",
                when=F["no_matches"],
            ),
            Const(
                "<b>🔍 Поиск по расписанию</b>\n\n"
                "За этот день расписания пока нет.",
                when=~F["no_matches"] & ~F["has_entities"],
            ),
            ScrollingGroup(
                Select(
                    Format("{item[1]}"),
                    id="br_entity_t",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=on_browse_entity,
                ),
                id="br_scroll_t",
                width=2,
                height=8,
                hide_on_single_page=True,
                when=F["has_entities"] & F["is_teacher"],
            ),
            ScrollingGroup(
                Select(
                    Format("{item[1]}"),
                    id="br_entity_a",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=on_browse_entity,
                ),
                id="br_scroll_a",
                width=3,
                height=8,
                hide_on_single_page=True,
                when=F["has_entities"] & ~F["is_teacher"] & ~F["is_group"],
            ),
            ScrollingGroup(
                Select(
                    Format("{item[1]}"),
                    id="br_entity_g",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=on_browse_entity,
                ),
                id="br_scroll_g",
                width=3,
                height=8,
                hide_on_single_page=True,
                when=F["has_entities"] & F["is_group"],
            ),
            Row(
                Button(
                    Format("{today_btn}"),
                    id="br_day_today",
                    on_click=on_browse_day_today,
                ),
                Button(
                    Format("{next_btn}"),
                    id="br_day_next",
                    on_click=on_browse_day_next,
                ),
            ),
            Button(
                Const("✖ Сбросить фильтр"),
                id="br_query_reset",
                on_click=on_browse_query_reset,
                when=F["has_query"],
            ),
            SwitchTo(
                Const("◀️ Назад"), id="br_pick_back", state=UserMenuSG.browse
            ),
            MessageInput(on_browse_query_input),
            state=UserMenuSG.browse_pick,
            getter=get_browse_pick_data,
        ),
    )
