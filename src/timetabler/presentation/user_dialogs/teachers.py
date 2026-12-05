import html
from typing import Any

from aiogram import F
from aiogram.types import (
    CallbackQuery,
    Message,
)
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.api.entities import ChatEvent
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import (
    Button,
    ScrollingGroup,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from aiogram_dialog.widgets.widget_event import SimpleEventProcessor
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.config import RevisionsConfig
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
    return {
        "teachers": [(t, t) for t in teachers],
        "has_teachers": bool(teachers),
    }


async def _teacher_index(
    schedule_catalog: ScheduleCatalog,
    teacher_directory: TeacherDirectory,
    revisions_config: RevisionsConfig,
) -> list[str]:
    today = schedule_today(revisions_config.update_timezone)
    names: set[str] = set()
    for for_date in (today, next_study_day(today)):
        day = await schedule_catalog.day_schedule(for_date)
        names.update(day_teachers(day))
    return await teacher_directory.merged_index(names)


async def on_teacher_remove(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["teacher_remove_pending"] = item_id
    await manager.switch_to(UserMenuSG.teacher_remove_confirm)


async def get_teacher_remove_data(
    dialog_manager: DialogManager,
    **kwargs: Any,
) -> dict[str, Any]:
    teacher = str(dialog_manager.dialog_data.get("teacher_remove_pending") or "")
    return {"teacher_safe": html.escape(teacher)}


@inject
async def on_teacher_remove_confirm(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    subscriptions: FromDishka[UserSubscriptionService],
) -> None:
    teacher = str(manager.dialog_data.pop("teacher_remove_pending", ""))
    if teacher:
        await subscriptions.set_teacher_membership(call.from_user.id, teacher, False)
        await call.answer(f"➖ {teacher} убран из подписок")
    else:
        await call.answer()
    await manager.switch_to(UserMenuSG.teachers)


async def on_teacher_remove_cancel(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
) -> None:
    manager.dialog_data.pop("teacher_remove_pending", None)
    await call.answer()
    await manager.switch_to(UserMenuSG.teachers)


@inject
async def get_teacher_add_data(
    dialog_manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    teacher_directory: FromDishka[TeacherDirectory],
    users: FromDishka[UserLookupRepository],
    revisions_config: FromDishka[RevisionsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    query = str(dialog_manager.dialog_data.get("teacher_query") or "")
    index = await _teacher_index(schedule_catalog, teacher_directory, revisions_config)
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
        candidates = list[str]()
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
    revisions_config: FromDishka[RevisionsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    query = str(dialog_manager.dialog_data.get("self_query") or "")
    index = await _teacher_index(schedule_catalog, teacher_directory, revisions_config)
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
    await manager.switch_to(UserMenuSG.subscriptions)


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

def build_teacher_windows() -> list[Window]:
    return [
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
                Select[str](
                    Format("{item[1]}"),
                    id="self_teacher_sel",
                    item_id_getter=lambda x: x[0],
                    items="candidates",
                    on_click=SimpleEventProcessor(on_self_teacher_pick),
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
                state=UserMenuSG.subscriptions,
                when=~F["onboarding"],
            ),
            MessageInput(on_self_query_input),
            state=UserMenuSG.teacher_self,
            getter=get_teacher_self_data,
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
                Select[str](
                    Format("{item[1]}"),
                    id="teachers_sel",
                    item_id_getter=lambda x: x[0],
                    items="teachers",
                    on_click=SimpleEventProcessor(on_teacher_remove),
                ),
                id="teachers_scroll",
                width=1,
                height=6,
                hide_on_single_page=True,
                when=F["has_teachers"],
            ),
            SwitchTo(Const("➕ Добавить"), id="teacher_add_btn", state=UserMenuSG.teacher_add),
            SwitchTo(Const("◀️ Назад"), id="teachers_back", state=UserMenuSG.subscriptions),
            state=UserMenuSG.teachers,
            getter=get_teachers_data,
        ),
        Window(
            Format(
                "<b>👤 Отписка от преподавателя</b>\n\n"
                "Точно отписаться от {teacher_safe}?"
            ),
            Button(
                Const("✅ Да, отписаться"),
                id="teacher_remove_yes",
                on_click=on_teacher_remove_confirm,
            ),
            Button(
                Const("◀️ Отмена"),
                id="teacher_remove_no",
                on_click=on_teacher_remove_cancel,
            ),
            state=UserMenuSG.teacher_remove_confirm,
            getter=get_teacher_remove_data,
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
                Select[str](
                    Format("{item[1]}"),
                    id="teacher_candidates",
                    item_id_getter=lambda x: x[0],
                    items="candidates",
                    on_click=SimpleEventProcessor(on_teacher_pick),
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
    ]
