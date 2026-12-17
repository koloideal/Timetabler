from datetime import date
from typing import Any

from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.api.entities import ChatEvent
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

from timetabler.application.config import RevisionsConfig
from timetabler.application.exceptions import SheetAccessError
from timetabler.application.ports.repositories import UserLookupRepository
from timetabler.application.recipients.study_group import (
    StudyGroupService,
)
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.poller import next_study_day, schedule_today
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.publishing.resend_day import ResendDay
from timetabler.application.scheduling.revisions import RevisionCatalog
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import Revision
from timetabler.domain.users import SubgroupMode
from timetabler.domain.revisions import RevisionStatus
from timetabler.presentation.admin_dialogs.states import AdminPanelSG
from timetabler.presentation.messages import preview as schedule_preview
from timetabler.presentation.messages import subgroup_markup
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.presentation.messages.day_schedule import with_schedule_notice
from timetabler.presentation.telegram.rich import send_rich_blocks


def _picked_schedule_date(manager: DialogManager, revisions_config: RevisionsConfig) -> date:
    raw = manager.dialog_data.get("schedule_date")
    if raw:
        return date.fromisoformat(raw)
    return next_study_day(schedule_today(revisions_config.update_timezone))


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
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    await _open_schedule_day(
        call, manager,
        schedule_today(revisions_config.update_timezone), schedule_catalog,
    )


@inject
async def on_schedule_tomorrow(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    await _open_schedule_day(
        call, manager,
        next_study_day(schedule_today(revisions_config.update_timezone)),
        schedule_catalog,
    )


@inject
async def get_schedule_view_data(
    dialog_manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    study_group_service: FromDishka[StudyGroupService],
    revision_catalog: FromDishka[RevisionCatalog],
    revisions_config: FromDishka[RevisionsConfig],
    messages_config: FromDishka[MessagesConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    target = _picked_schedule_date(dialog_manager, revisions_config)
    viewer = dialog_manager.middleware_data.get("event_from_user")
    day = await schedule_catalog.day_schedule(target, viewer.id if viewer else None)
    preview = schedule_preview(day, target, messages_config)
    groups = await study_group_service.list_groups()
    weekday = messages_config.weekdays_short[target.weekday()]

    overview = await revision_catalog.day_overview(target)
    pending = overview.pending
    if pending is not None:
        revision_status = f"⏸ ожидает аппрува — рев. #{pending.id}"
    elif overview.settling is not None:
        if overview.settling.status == RevisionStatus.ANOMALY_REVIEW:
            revision_status = f"🚨 проверка аномалий — рев. #{overview.settling.id}"
        else:
            revision_status = f"⏳ собирается — рев. #{overview.settling.id}"
    elif overview.published is not None:
        revision_status = f"✅ опубликовано — рев. #{overview.published.id}"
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
    revision_catalog: RevisionCatalog,
    revisions_config: RevisionsConfig,
) -> Revision | None:
    target = _picked_schedule_date(manager, revisions_config)
    return await revision_catalog.pending_for_date(target)


@inject
async def on_revision_approve_day(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    revision_catalog: FromDishka[RevisionCatalog],
    publish_revision: FromDishka[PublishRevision],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    revision = await _pending_for_date(manager, revision_catalog, revisions_config)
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
    revision_catalog: FromDishka[RevisionCatalog],
    transitions: FromDishka[RevisionTransitions],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    revision = await _pending_for_date(manager, revision_catalog, revisions_config)
    if revision is None:
        await call.answer("⚠️ Нет ревизии на реджект", show_alert=True)
        return
    await transitions.reject(revision)
    await call.answer("❌ Ревизия отклонена", show_alert=True)


async def _send_schedule_preview(
    call: CallbackQuery,
    manager: DialogManager,
    group_id: int | None,
    schedule_catalog: ScheduleCatalog,
    revisions_config: RevisionsConfig,
    messages_config: MessagesConfig,
    user_service: UserLookupRepository,
) -> None:
    target = _picked_schedule_date(manager, revisions_config)
    day = await schedule_catalog.day_schedule(target, call.from_user.id)
    user = await user_service.get_by_id(call.from_user.id)
    mode = user.mode_for(group_id) if user and group_id is not None else SubgroupMode.ALL
    preview = schedule_preview(
        day, target, messages_config, group_id, mode=mode, is_compact=True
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
    blocks = with_schedule_notice(blocks, day, messages_config)
    if call.bot is not None:
        await send_rich_blocks(call.bot, call.from_user.id, blocks, markup)
    await call.answer()


@inject
async def on_schedule_group_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    schedule_catalog: FromDishka[ScheduleCatalog],
    revisions_config: FromDishka[RevisionsConfig],
    messages_config: FromDishka[MessagesConfig],
    user_service: FromDishka[UserLookupRepository],
) -> None:
    await _send_schedule_preview(
        call, manager, int(item_id),
        schedule_catalog, revisions_config, messages_config, user_service,
    )


@inject
async def on_schedule_all_groups(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    revisions_config: FromDishka[RevisionsConfig],
    messages_config: FromDishka[MessagesConfig],
    user_service: FromDishka[UserLookupRepository],
) -> None:
    await _send_schedule_preview(
        call, manager, None,
        schedule_catalog, revisions_config, messages_config, user_service,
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
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    await _send_schedule_xlsx(
        call, _picked_schedule_date(manager, revisions_config), sheets_service
    )

@inject
async def on_resend_day(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    resend_day: FromDishka[ResendDay],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    target = _picked_schedule_date(manager, revisions_config)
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
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    target = _picked_schedule_date(manager, revisions_config)
    await sheets_service.set_last_hash(target.weekday(), "")
    await call.answer(
        "🔄 Лист будет перечитан на ближайшем опросе (до 3 минут)",
        show_alert=True,
    )


def build_schedule_windows() -> list[Window]:
    return [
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
    ]
