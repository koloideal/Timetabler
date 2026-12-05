from collections.abc import Awaitable, Callable
from typing import Any
from zoneinfo import ZoneInfo

from aiogram.types import CallbackQuery
from aiogram_dialog import DialogManager
from aiogram_dialog.widgets.kbd import (
    Button,
    Select,
)
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.administration.delivery_errors import DeliveryErrorsService
from timetabler.application.config import AppConfig
from timetabler.application.recipients.user import UserService
from timetabler.presentation.admin_dialogs.states import AdminPanelSG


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
