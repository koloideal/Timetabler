from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    InputRichBlockUnion,
)
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.widgets.kbd import (
    Button,
    Row,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.config import RevisionsConfig
from timetabler.application.ports.repositories import UserLookupRepository
from timetabler.application.recipients.study_group import StudyGroupService
from timetabler.application.recipients.user_preferences import UserPreferenceService
from timetabler.application.scheduling.browse import (
    lessons_for_teacher,
)
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.poller import next_study_day, schedule_today
from timetabler.domain.schedule import DaySchedule, ResolvedLesson
from timetabler.domain.timing import first_event, now_status
from timetabler.domain.users import User, UserRole
from timetabler.presentation.messages import (
    format_browse_schedule,
    group_messages,
    now_status_text,
    with_home_button,
)
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.presentation.messages.day_schedule import with_schedule_notice
from timetabler.presentation.telegram.rich import send_rich_blocks
from timetabler.presentation.user_dialogs.chats import on_my_chats
from timetabler.presentation.user_dialogs.shared import (
    _day_btn_label,
    _no_schedule_alert,
    _teacher_lessons,
    _user_lessons,
)
from timetabler.presentation.user_dialogs.states import UserMenuSG


async def _section_status(
    lessons_fn: Callable[[DaySchedule], list[ResolvedLesson]],
    schedule_catalog: ScheduleCatalog,
    messages_config: MessagesConfig,
    tz: ZoneInfo,
    now: datetime,
    viewer_id: int,
) -> str:
    now_sec = now.hour * 3600 + now.minute * 60 + now.second
    day = await schedule_catalog.day_schedule(now.date(), viewer_id)
    status = now_status(lessons_fn(day), now_sec)
    next_first = None
    next_label = "завтра"
    if status.kind in {"done", "empty"}:
        next_date = next_study_day(now.date())
        next_day = await schedule_catalog.day_schedule(next_date, viewer_id)
        next_first = first_event(lessons_fn(next_day))
        if next_date != now.date() + timedelta(days=1):
            next_label = (
                f"{messages_config.weekdays_full[next_date.weekday()]} "
                f"{next_date.strftime('%d.%m')}"
            )
    return now_status_text(status, next_first, next_label)


async def _now_info(
    user: User | None,
    schedule_catalog: ScheduleCatalog,
    revisions_config: RevisionsConfig,
    messages_config: MessagesConfig,
) -> str:
    if user is None:
        return ""
    is_teacher = user.role == UserRole.TEACHER and user.self_teacher
    if not is_teacher and not user.groups and user.main_group is None:
        return ""
    tz = ZoneInfo(revisions_config.update_timezone)
    now = datetime.now(tz)

    if not is_teacher:
        return await _section_status(
            lambda day: _user_lessons(day, user),
            schedule_catalog, messages_config, tz, now, user.user_id,
        )

    sections = []
    own = await _section_status(
        lambda day: _teacher_lessons(day, user.self_teacher or ""),
        schedule_catalog, messages_config, tz, now, user.user_id,
    )
    sections.append(f"👤 <b>Ваши занятия</b>\n{own}")
    if user.groups or user.main_group is not None:
        group_part = await _section_status(
            lambda day: _user_lessons(day, user),
            schedule_catalog, messages_config, tz, now, user.user_id,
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
    user_service: FromDishka[UserLookupRepository],
    study_group_service: FromDishka[StudyGroupService],
    schedule_catalog: FromDishka[ScheduleCatalog],
    revisions_config: FromDishka[RevisionsConfig],
    messages_config: FromDishka[MessagesConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await user_service.get_by_id(event_from_user.id) if event_from_user else None
    main = str(user.main_group) if user and user.main_group is not None else None
    subscribed = {
        g for g in (user.groups if user else ()) if str(g) != main
    }
    aliases = {
        str(g.group_id): g.alias
        for g in await study_group_service.list_groups()
    }
    labels = [
        f"{g} — <i>{aliases[str(g)]}</i>" if aliases.get(str(g)) else str(g)
        for g in sorted(subscribed)
    ]
    title = "📅 Timetabler"
    if main:
        title += f" · <b>{main}</b>"
    enabled = user.notifications_enabled if user else True
    now_info = await _now_info(user, schedule_catalog, revisions_config, messages_config)
    today = schedule_today(revisions_config.update_timezone)
    next_date = next_study_day(today)
    return {
        "title": title,
        "watched_block": (
            f"\n\n👀 <b>Наблюдаю:</b> {', '.join(labels)}" if labels else ""
        ),
        "tomorrow_btn": _day_btn_label(next_date, messages_config),
        "notifications_btn": (
            "🔔 Рассылка со звуком" if enabled else "🔕 Рассылка без звука"
        ),
        "now_block": f"\n\n{now_info}" if now_info else "",
    }


@inject
async def on_toggle_notifications(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    preferences: FromDishka[UserPreferenceService],
) -> None:
    updated = await preferences.toggle_notifications(call.from_user.id)
    enabled = updated.notifications_enabled if updated else True
    await call.answer(
        "🔔 Обновления расписания — со звуком"
        if enabled
        else "🔕 Обновления приходят без звука"
    )


async def _send_view_messages(
    call: CallbackQuery,
    manager: DialogManager,
    views: list[tuple[list[InputRichBlockUnion], InlineKeyboardMarkup | None]],
    key: str,
) -> None:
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
    if call.bot is None:
        return
    sent: list[int] = []
    for blocks, markup in views:
        msg = await send_rich_blocks(
            call.bot, call.from_user.id, blocks, with_home_button(markup)
        )
        sent.append(msg.message_id)
    views_map[key] = sent


async def _show_schedule(
    call: CallbackQuery,
    manager: DialogManager,
    for_date: date,
    user_service: UserLookupRepository,
    schedule_catalog: ScheduleCatalog,
    messages_config: MessagesConfig,
) -> None:
    user = await user_service.get_by_id(call.from_user.id)
    is_teacher = (
        user is not None and user.role == UserRole.TEACHER and user.self_teacher
    )
    if user is None or (not user.groups and user.main_group is None and not is_teacher):
        await call.answer("❌ Сначала настройте подписки в меню", show_alert=True)
        return
    groups = list(user.groups)
    if user.main_group is not None:
        groups = [user.main_group] + [
            g for g in groups if g != user.main_group
        ]
    day = await schedule_catalog.day_schedule(for_date, call.from_user.id)
    messages = [
        msg
        for g in groups
        for msg in group_messages(
            day, for_date, [g], messages_config,
            mode=user.mode_for(g),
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
            await call.answer(_no_schedule_alert(), show_alert=True)
        return
    views: list[tuple[list[InputRichBlockUnion], InlineKeyboardMarkup | None]] = []
    if teacher_lessons and user is not None and user.self_teacher:
        blocks = format_browse_schedule(
            "teacher", user.self_teacher, for_date, teacher_lessons, day, messages_config
        )
        blocks = with_schedule_notice(blocks, day, messages_config)
        views.append((blocks, None))
    for blocks, markup in messages:
        blocks = with_schedule_notice(blocks, day, messages_config)
        views.append((blocks, markup))
    await _send_view_messages(
        call, manager, views, f"sched:{for_date.isoformat()}"
    )
    await call.answer()


@inject
async def on_show_today(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserLookupRepository],
    schedule_catalog: FromDishka[ScheduleCatalog],
    revisions_config: FromDishka[RevisionsConfig],
    messages_config: FromDishka[MessagesConfig],
) -> None:
    await _show_schedule(
        call, manager, schedule_today(revisions_config.update_timezone),
        user_service, schedule_catalog, messages_config,
    )


@inject
async def on_show_tomorrow(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    user_service: FromDishka[UserLookupRepository],
    schedule_catalog: FromDishka[ScheduleCatalog],
    revisions_config: FromDishka[RevisionsConfig],
    messages_config: FromDishka[MessagesConfig],
) -> None:
    await _show_schedule(
        call, manager,
        next_study_day(schedule_today(revisions_config.update_timezone)),
        user_service, schedule_catalog, messages_config,
    )

def build_schedule_view_windows() -> list[Window]:
    return [
        Window(
            Format(
                "{title}"
                "{watched_block}"
                "{now_block}"
            ),
            Const("\n\n<i>powered by <b>kolo</b></i> 🦀"),
            Row(
                Button(Const("📅 Сегодня"), id="u_sched_today", on_click=on_show_today),
                Button(Format("{tomorrow_btn}"), id="u_sched_tomorrow", on_click=on_show_tomorrow),
            ),
            SwitchTo(Const("🔍 Поиск по расписанию"), id="u_browse", state=UserMenuSG.browse),
            Row(
                SwitchTo(Const("⭐ Подписки"), id="u_groups", state=UserMenuSG.subscriptions),
                Button(Const("💬 Чаты"), id="u_chats", on_click=on_my_chats),
            ),
            SwitchTo(Const("✉️ Обратная связь"), id="u_feedback", state=UserMenuSG.feedback),
            Button(Format("{notifications_btn}"), id="u_notify", on_click=on_toggle_notifications),
            state=UserMenuSG.main,
            getter=get_user_menu_data,
        ),
    ]
