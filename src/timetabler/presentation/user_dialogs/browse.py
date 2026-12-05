import html
from datetime import date
from typing import Any

from aiogram import F
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    InputRichBlockUnion,
    Message,
)
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.api.entities import ChatEvent
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import (
    Button,
    Row,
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
from timetabler.application.scheduling.browse import (
    day_audiences,
    day_teachers,
    fuzzy_match,
    lessons_for_audience,
    lessons_for_teacher,
)
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.poller import next_study_day, schedule_today
from timetabler.application.scheduling.teacher_directory import TeacherDirectory
from timetabler.domain.users import SubgroupMode
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.presentation.messages import (
    format_browse_schedule,
    group_messages,
    teacher_follow_markup,
)
from timetabler.presentation.messages.day_schedule import with_schedule_notice
from timetabler.presentation.user_dialogs.schedule_views import _send_view_messages
from timetabler.presentation.user_dialogs.shared import (
    _no_schedule_alert,
)
from timetabler.presentation.user_dialogs.states import UserMenuSG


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
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    manager.dialog_data["browse_date"] = schedule_today(
        revisions_config.update_timezone
    ).isoformat()
    manager.dialog_data.pop("browse_query", None)
    await call.answer()


@inject
async def on_browse_day_next(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    next_date = next_study_day(
        schedule_today(revisions_config.update_timezone)
    )
    day = await schedule_catalog.day_schedule(next_date, call.from_user.id)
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
    schedule_catalog: FromDishka[ScheduleCatalog],
    teacher_directory: FromDishka[TeacherDirectory],
    revisions_config: FromDishka[RevisionsConfig],
    messages_config: FromDishka[MessagesConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    today = schedule_today(revisions_config.update_timezone)
    kind, for_date = _browse_context(dialog_manager, today)
    viewer = dialog_manager.middleware_data.get("event_from_user")
    day = await schedule_catalog.day_schedule(for_date, viewer.id if viewer else None)
    if kind == "teacher":
        entities = await teacher_directory.merged_index(day_teachers(day))
    elif kind == "audience":
        entities = day_audiences(day)
    else:
        entities = [str(g) for g in sorted(day.by_group)]
    query = str(dialog_manager.dialog_data.get("browse_query") or "")
    total = len(entities)
    if query and entities:
        entities = fuzzy_match(query, entities)
    weekday = messages_config.weekdays_short[for_date.weekday()]
    next_date = next_study_day(today)
    browse_kinds = {
        "teacher": "👤 Преподаватель",
        "audience": "🚪 Аудитория",
        "group": "🎓 Группа",
    }
    return {
        "title": (
            f"{browse_kinds.get(kind, kind)} · "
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
            f"{'🟢' if for_date == today else '⚪'} Сегодня"
        ),
        "next_btn": (
            f"{'🟢' if for_date == next_date else '⚪'} "
            f"{messages_config.weekdays_short[next_date.weekday()]}, "
            f"{next_date.strftime('%d.%m')}"
        ),
    }


async def on_browse_query_input(
    message: ChatEvent,
    widget: MessageInput,
    manager: DialogManager,
) -> None:
    text = (message.text or "").strip() if isinstance(message, Message) else ""
    manager.dialog_data["browse_query"] = text or None


async def on_browse_query_reset(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    manager.dialog_data.pop("browse_query", None)
    await call.answer()


@inject
async def on_browse_entity(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    schedule_catalog: FromDishka[ScheduleCatalog],
    revisions_config: FromDishka[RevisionsConfig],
    messages_config: FromDishka[MessagesConfig],
    users: FromDishka[UserLookupRepository],
) -> None:
    kind, for_date = _browse_context(
        manager, schedule_today(revisions_config.update_timezone)
    )
    day = await schedule_catalog.day_schedule(for_date, call.from_user.id)
    if kind == "group":
        messages = group_messages(
            day, for_date, [int(item_id)], messages_config, mode=SubgroupMode.ALL, is_compact=True
        )
        if not messages:
            await call.answer(_no_schedule_alert(), show_alert=True)
            return
        views: list[tuple[list[InputRichBlockUnion], InlineKeyboardMarkup | None]] = [
            (
                with_schedule_notice(blocks, day, messages_config),
                markup,
            )
            for blocks, markup in messages
        ]
        await _send_view_messages(
            call, manager, views,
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
        await call.answer(
            f"📭 У {item_id} нет занятий в этот день"
            if kind == "teacher"
            else "📭 Аудитория свободна в этот день",
            show_alert=True,
        )
        return
    blocks = format_browse_schedule(
        kind, item_id, for_date, lessons, day, messages_config
    )
    blocks = with_schedule_notice(blocks, day, messages_config)
    markup = None
    if kind == "teacher":
        user = await users.get_by_id(call.from_user.id)
        markup = teacher_follow_markup(
            item_id, bool(user and item_id in user.teachers)
        )
    await _send_view_messages(
        call, manager, [(blocks, markup)],
        f"browse:{for_date.isoformat()}:{kind}:{item_id}",
    )
    await call.answer()

def build_browse_windows() -> list[Window]:
    return [
        Window(
            Const(
                "<b>🔍 Поиск по расписанию</b>\n\n"
                "Покажу занятия за выбранный день — по группе, "
                "преподавателю или аудитории:"
            ),
            Button(
                Const("🎓 Расписание группы"),
                id="br_group",
                on_click=on_browse_group,
            ),
            Button(
                Const("👤 Расписание преподавателя"),
                id="br_teacher",
                on_click=on_browse_teacher,
            ),
            Button(
                Const("🚪 Занятость аудитории"),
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
                Select[str](
                    Format("{item[1]}"),
                    id="br_entity_t",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=SimpleEventProcessor(on_browse_entity),
                ),
                id="br_scroll_t",
                width=2,
                height=8,
                hide_on_single_page=True,
                when=F["has_entities"] & F["is_teacher"],
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="br_entity_a",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=SimpleEventProcessor(on_browse_entity),
                ),
                id="br_scroll_a",
                width=3,
                height=8,
                hide_on_single_page=True,
                when=F["has_entities"] & ~F["is_teacher"] & ~F["is_group"],
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="br_entity_g",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=SimpleEventProcessor(on_browse_entity),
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
    ]
