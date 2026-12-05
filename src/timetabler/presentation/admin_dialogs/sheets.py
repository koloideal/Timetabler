import logging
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
from timetabler.application.exceptions import SheetAccessError
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.presentation.admin_dialogs.states import AdminPanelSG


@inject
async def get_sheets_list_data(
    dialog_manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    sources = {s.weekday: s for s in await sheets_service.list_sources()}
    sheets_data = []
    for weekday in range(6):
        source = sources.get(weekday)
        spreadsheet_id = source.spreadsheet_id if source else None
        sheets_data.append((
            f"{app_config.weekdays_short[weekday]} — {spreadsheet_id or '—'}",
            str(weekday),
        ))
    return {"sheets": sheets_data}


async def on_weekday_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["selected_weekday"] = int(item_id)
    await manager.switch_to(AdminPanelSG.sheet_detail)


@inject
async def get_sheet_detail_data(
    dialog_manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    weekday = dialog_manager.dialog_data.get("selected_weekday")
    if weekday is None:
        return {}

    source = await sheets_service.get_source(weekday)
    return {
        "weekday_name": app_config.weekdays_short[weekday],
        "spreadsheet_id": (source.spreadsheet_id if source else None) or "—",
        "last_header": (source.last_header if source else None) or "—",
        "has_id": bool(source and source.spreadsheet_id),
    }


@inject
async def on_sheet_clear(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
) -> None:
    weekday = manager.dialog_data.get("selected_weekday")
    if weekday is None:
        await call.answer("❌ День не выбран", show_alert=True)
        return

    await sheets_service.set_spreadsheet(weekday, None)
    await call.answer("🗑 ID очищен", show_alert=True)
    await manager.switch_to(AdminPanelSG.sheets_list)


@inject
async def on_sheet_id_input(
    message: Message,
    widget: MessageInput,
    manager: DialogManager,
    sheets_service: FromDishka[SheetsService],
    settings_service: FromDishka[SettingsService],
    app_config: FromDishka[AppConfig],
) -> None:
    weekday = manager.dialog_data.get("selected_weekday")
    if weekday is None:
        await manager.switch_to(AdminPanelSG.sheets_list)
        return

    text = (message.text or "").strip()
    url_match = re.search(app_config.sheets_settings.spreadsheet_url_pattern, text)
    spreadsheet_id = url_match.group(1) if url_match else text

    if not re.fullmatch(app_config.sheets_settings.spreadsheet_id_pattern, spreadsheet_id):
        await message.answer(
            "❌ Не похоже на ID таблицы\n\n"
            "<i>Пришлите ID или ссылку вида docs.google.com/spreadsheets/d/&lt;ID&gt;/edit</i>"
        )
        return

    settings = await settings_service.get_sheets_settings()
    try:
        probe = await sheets_service.probe_spreadsheet(spreadsheet_id, settings.date_cell)
    except SheetAccessError as e:
        await message.answer(f"❌ Таблица недоступна: {e}")
        return
    except Exception:
        logging.getLogger(__name__).exception(
            "Unexpected error reading sheet %s", spreadsheet_id
        )
        await message.answer("❌ Не удалось прочитать таблицу (подробности в логах)")
        return
    if not probe.ok:
        text = f"❌ Таблица недоступна: {probe.error}"
        if probe.service_account_email:
            text += (
                f"\n\n💡 Расшарьте её на сервисный аккаунт:\n"
                f"<code>{probe.service_account_email}</code>"
            )
        await message.answer(text)
        return

    await sheets_service.set_spreadsheet(weekday, spreadsheet_id)
    await message.answer("✅ Таблица привязана")
    await manager.switch_to(AdminPanelSG.sheets_list)
