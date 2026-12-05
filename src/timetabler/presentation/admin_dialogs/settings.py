import re
from typing import Any

from aiogram.types import CallbackQuery, Message
from aiogram_dialog import DialogManager
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import (
    Button,
    Select,
)
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import AppConfig
from timetabler.application.scheduling.publishing.resend_day import ResendDay
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.presentation.admin_dialogs.schedule import _picked_schedule_date
from timetabler.presentation.admin_dialogs.states import AdminPanelSG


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
