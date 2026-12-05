import re
from typing import Any

from aiogram.types import CallbackQuery, Message
from aiogram_dialog import DialogManager, Window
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

from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import SheetsSettingsConfig
from timetabler.presentation.admin_dialogs.states import AdminPanelSG


@inject
async def get_sheets_settings_data(
    dialog_manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    settings = await settings_service.get_sheets_settings()
    cfg = sheets_settings_config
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
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
) -> None:
    cfg = sheets_settings_config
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
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    key = dialog_manager.dialog_data.get("setting_key") or ""
    label = dict(sheets_settings_config.fields).get(key, "?")
    return {"setting_label": label[:1].upper() + label[1:]}


@inject
async def on_setting_input(
    message: Message,
    widget: MessageInput,
    manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
) -> None:
    cfg = sheets_settings_config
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


async def on_dash_refresh(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    await call.answer("🔄")

def build_settings_windows() -> list[Window]:
    return [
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
    ]
