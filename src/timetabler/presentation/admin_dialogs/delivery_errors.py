from collections.abc import Awaitable, Callable
from typing import Any
from zoneinfo import ZoneInfo

from aiogram.types import CallbackQuery
from aiogram_dialog import DialogManager, Window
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

from timetabler.application.administration.delivery_errors import DeliveryErrorsService
from timetabler.application.config import RevisionsConfig
from timetabler.application.models import DeliveryErrorFilter
from timetabler.presentation.admin_dialogs.states import AdminPanelSG


def _error_kind_icons() -> dict[str, str]:
    return {"dm": "👤", "chat": "💬", "channel": "📢"}


@inject
async def get_delivery_errors_data(
    dialog_manager: DialogManager,
    delivery_errors: FromDishka[DeliveryErrorsService],
    revisions_config: FromDishka[RevisionsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    tz = ZoneInfo(revisions_config.update_timezone)
    flt = DeliveryErrorFilter(dialog_manager.dialog_data.get("errors_filter") or "all")
    dashboard = await delivery_errors.dashboard(50, flt)
    items = []
    for row in dashboard.rows:
        when = (
            row.sent_at.astimezone(tz).strftime("%d.%m %H:%M")
            if row.sent_at
            else "—"
        )
        icon = _error_kind_icons().get(row.kind, "❓")
        day = f"{row.for_date.strftime('%d.%m')} · " if row.for_date else ""
        who = f"@{row.username}" if row.username else str(row.chat_id)
        items.append(
            (f"{icon} {day}{when} · {who}", str(row.id)),
        )
    return {
        "errors": items,
        "has_errors": bool(items),
        "filter": flt,
        "all_btn": f"{'🟢' if flt == 'all' else '⚪'} Все ({dashboard.total_count})",
        "blocked_btn": (
            f"{'🟢' if flt == 'blocked' else '⚪'} 🚫 Заблокировали бота ({dashboard.blocked_count})"
        ),
        "other_btn": (
            f"{'🟢' if flt == 'other' else '⚪'} ❌ Ошибки ({dashboard.other_count})"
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
    revisions_config: FromDishka[RevisionsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    delivery_id = dialog_manager.dialog_data.get("selected_error_id")
    if not delivery_id:
        return {}
    row = await delivery_errors.get_failed(int(delivery_id))
    if row is None:
        return {}
    tz = ZoneInfo(revisions_config.update_timezone)
    icon = _error_kind_icons().get(row.kind, "❓")
    user_label = (
        f"@{row.username} ({row.chat_id})" if row.username
        else str(row.chat_id) if row.user_exists else "—"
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
        "has_user": row.user_exists,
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

def build_delivery_error_windows() -> list[Window]:
    return [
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
    ]
