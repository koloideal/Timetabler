import html
from typing import Any

from aiogram.types import (
    CallbackQuery,
    Message,
)
from aiogram_dialog import DialogManager
from aiogram_dialog.api.entities import ChatEvent
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import (
    Button,
    Select,
)
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.config import AppConfig
from timetabler.application.ports.repositories import UserLookupRepository
from timetabler.application.recipients.user_moderation import UserModerationService
from timetabler.application.recipients.user_subscriptions import UserSubscriptionService
from timetabler.application.scheduling.browse import (
    day_teachers,
    fuzzy_match,
    pe_teacher_name,
)
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.poller import next_study_day, schedule_today
from timetabler.application.scheduling.teacher_directory import TeacherDirectory
from timetabler.domain.users import UserRole
from timetabler.presentation.user_dialogs.shared import (
    _onboarding,
)
from timetabler.presentation.user_dialogs.states import UserMenuSG


@inject
async def get_teachers_data(
    dialog_manager: DialogManager,
    users: FromDishka[UserLookupRepository],
    **kwargs: Any,
) -> dict[str, Any]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await users.get_by_id(event_from_user.id) if event_from_user else None
    teachers = sorted(user.teachers, key=str.lower) if user else []
    is_teacher_role = user is not None and user.role == UserRole.TEACHER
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
    schedule_catalog: ScheduleCatalog,
    teacher_directory: TeacherDirectory,
    app_config: AppConfig,
) -> list[str]:
    today = schedule_today(app_config.revisions.update_timezone)
    names: set[str] = set()
    for for_date in (today, next_study_day(today)):
        day = await schedule_catalog.day_schedule(for_date)
        names.update(day_teachers(day))
    return await teacher_directory.merged_index(names)


@inject
async def on_teacher_remove(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    subscriptions: FromDishka[UserSubscriptionService],
) -> None:
    await subscriptions.set_teacher_membership(call.from_user.id, item_id, False)
    await call.answer(f"➖ {item_id} убран из подписок")


@inject
async def get_teacher_add_data(
    dialog_manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    teacher_directory: FromDishka[TeacherDirectory],
    users: FromDishka[UserLookupRepository],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    query = str(dialog_manager.dialog_data.get("teacher_query") or "")
    index = await _teacher_index(schedule_catalog, teacher_directory, app_config)
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await users.get_by_id(event_from_user.id) if event_from_user else None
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
    text = (message.text or "").strip() if isinstance(message, Message) else ""
    manager.dialog_data["teacher_query"] = text or None


@inject
async def on_teacher_pick(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    subscriptions: FromDishka[UserSubscriptionService],
) -> None:
    await subscriptions.set_teacher_membership(call.from_user.id, item_id, True)
    await call.answer(f"✅ Подписка на {item_id}")
    manager.dialog_data.pop("teacher_query", None)
    await manager.switch_to(UserMenuSG.teachers)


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
    schedule_catalog: FromDishka[ScheduleCatalog],
    teacher_directory: FromDishka[TeacherDirectory],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    query = str(dialog_manager.dialog_data.get("self_query") or "")
    index = await _teacher_index(schedule_catalog, teacher_directory, app_config)
    matched = fuzzy_match(query, index) if query else index
    candidates = [t for t in matched if t != pe_teacher_name()]
    return {
        "candidates": [(t, t) for t in candidates],
        "has_candidates": bool(candidates),
        "has_index": bool(index),
        "pe_label": pe_teacher_name(),
        "onboarding": _onboarding(dialog_manager),
    }


async def on_self_query_input(
    message: ChatEvent,
    widget: MessageInput,
    manager: DialogManager,
) -> None:
    text = (message.text or "").strip() if isinstance(message, Message) else ""
    manager.dialog_data["self_query"] = text or None


async def _apply_self_teacher(
    call: CallbackQuery,
    manager: DialogManager,
    subscriptions: UserSubscriptionService,
    moderation: UserModerationService,
    name: str,
) -> None:
    if _onboarding(manager):
        manager.dialog_data["pending_self_teacher"] = name
        manager.dialog_data["pending_role"] = "teacher"
        await call.answer(f"👤 Вы — {name}")
        await manager.switch_to(UserMenuSG.pick_main)
        return
    await subscriptions.set_self_teacher(call.from_user.id, name)
    await moderation.set_role(call.from_user.id, UserRole.TEACHER)
    await call.answer(f"👤 Вы — {name}")
    manager.dialog_data.pop("self_query", None)
    await manager.switch_to(UserMenuSG.teachers)


@inject
async def on_self_teacher_pick(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    subscriptions: FromDishka[UserSubscriptionService],
    moderation: FromDishka[UserModerationService],
) -> None:
    await _apply_self_teacher(call, manager, subscriptions, moderation, item_id)


@inject
async def on_self_pe_pick(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    subscriptions: FromDishka[UserSubscriptionService],
    moderation: FromDishka[UserModerationService],
) -> None:
    await _apply_self_teacher(call, manager, subscriptions, moderation, pe_teacher_name())


@inject
async def on_self_teacher_clear(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    subscriptions: FromDishka[UserSubscriptionService],
) -> None:
    await subscriptions.set_self_teacher(call.from_user.id, None)
    await call.answer("👤 Фамилия убрана")
