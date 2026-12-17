import re
from dataclasses import dataclass
from typing import Any

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.api.entities import ShowMode
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import (
    Button,
    Group,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from aiogram_dialog.widgets.widget_event import SimpleEventProcessor
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.administration.settings import SettingsService
from timetabler.application.config import SheetsSettingsConfig
from timetabler.application.models import SheetsSettings
from timetabler.presentation.admin_dialogs.states import AdminPanelSG
from timetabler.presentation.messages.formatting import humanize_seconds


@dataclass(frozen=True)
class SettingCardCopy:
    emoji: str
    title: str
    description: str
    input_hint: str
    presets: tuple[int, ...] = ()


def setting_card_copy(key: str, cfg: SheetsSettingsConfig) -> SettingCardCopy:
    interval_hint = f"Введите интервал в секундах (минимум {cfg.min_poll_interval_seconds})"
    if key == cfg.poll_interval_key:
        return SettingCardCopy(
            emoji="⏱",
            title="Интервал опроса",
            description="Как часто бот перечитывает таблицы текущего и следующего учебного дня.",
            input_hint=interval_hint,
            presets=(60, 180, 300, 600),
        )
    if key == cfg.lookahead_poll_key:
        return SettingCardCopy(
            emoji="🔭",
            title="Дальний опрос",
            description=(
                "Как часто бот проверяет расписание на послезавтра, "
                "чтобы заранее заметить правки."
            ),
            input_hint=interval_hint,
            presets=(1800, 3600, 7200, 21600),
        )
    if key == cfg.anomaly_review_key:
        return SettingCardCopy(
            emoji="🚨",
            title="Проверка аномалий",
            description=(
                "Сколько времени бот держит ревизию с пересечениями и другими "
                "структурными ошибками перед публикацией. За это окно админы "
                "расписания могут исправить таблицу. 0 отключает паузу."
            ),
            input_hint=(
                "Введите паузу в секундах (0 — отключить, "
                f"максимум {cfg.max_anomaly_review_seconds})"
            ),
            presets=(300, 600, 1200, 1800),
        )
    if key == cfg.confirmation_key:
        return SettingCardCopy(
            emoji="✅",
            title="Подтверждение правок",
            description=(
                "Если включено, изменения расписания публикуются только после "
                "ручного подтверждения администратором. Если выключено — автоматически."
            ),
            input_hint="",
        )
    if key == cfg.schedule_range_key:
        return SettingCardCopy(
            emoji="📐",
            title="Диапазон расписания",
            description=(
                "Область листа, которую читает парсер, например A1:I200.\n\n"
                "⚠️ Технический параметр — ошибка здесь ломает чтение расписания."
            ),
            input_hint="Введите диапазон вида A1:I100, без имени листа",
        )
    if key == cfg.date_cell_key:
        return SettingCardCopy(
            emoji="📍",
            title="Ячейка даты",
            description=(
                "Ячейка листа, из которой бот читает дату расписания, например A1.\n\n"
                "⚠️ Технический параметр — ошибка здесь ломает чтение расписания."
            ),
            input_hint="Введите ячейку вида A1",
        )
    return SettingCardCopy(emoji="⚙️", title="Параметр", description="", input_hint="")


def validate_setting_value(
    key: str, text: str, cfg: SheetsSettingsConfig
) -> tuple[str | None, str | None]:
    if key == cfg.schedule_range_key:
        if not re.fullmatch(cfg.a1_range_pattern, text):
            return None, "❌ Диапазон должен быть вида A1:I100, без имени листа"
        return text.upper(), None
    if key == cfg.date_cell_key:
        if not re.fullmatch(cfg.a1_cell_pattern, text):
            return None, "❌ Ячейка должна быть вида A1"
        return text.upper(), None
    if key in cfg.interval_keys:
        if not text.isdigit():
            return None, "❌ Интервал должен быть целым числом секунд"
        value = int(text)
        if key == cfg.anomaly_review_key:
            if value > cfg.max_anomaly_review_seconds:
                return None, (
                    "❌ Пауза проверки должна быть не больше "
                    f"{cfg.max_anomaly_review_seconds} секунд"
                )
            return str(value), None
        if value < cfg.min_poll_interval_seconds:
            return None, (
                "❌ Интервал должен быть целым числом секунд "
                f"(минимум {cfg.min_poll_interval_seconds})"
            )
        return str(value), None
    return None, "❌ Неизвестный параметр"


def display_setting_value(
    key: str, settings: SheetsSettings, cfg: SheetsSettingsConfig
) -> str:
    if key == cfg.schedule_range_key:
        return settings.schedule_range
    if key == cfg.date_cell_key:
        return settings.date_cell
    if key == cfg.poll_interval_key:
        return humanize_seconds(settings.poll_interval_seconds)
    if key == cfg.lookahead_poll_key:
        return humanize_seconds(settings.lookahead_poll_seconds)
    if key == cfg.anomaly_review_key:
        return humanize_seconds(settings.anomaly_review_seconds)
    if key == cfg.confirmation_key:
        return "вкл" if settings.require_confirmation else "выкл"
    return "?"


def ordered_setting_keys(cfg: SheetsSettingsConfig) -> tuple[str, ...]:
    return (
        cfg.poll_interval_key,
        cfg.lookahead_poll_key,
        cfg.anomaly_review_key,
        cfg.confirmation_key,
        cfg.schedule_range_key,
        cfg.date_cell_key,
    )


@inject
async def get_settings_list_data(
    dialog_manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    cfg = sheets_settings_config
    settings = await settings_service.get_sheets_settings()
    items = []
    for key in ordered_setting_keys(cfg):
        copy = setting_card_copy(key, cfg)
        value = display_setting_value(key, settings, cfg)
        items.append((f"{copy.emoji} {copy.title} · {value}", key))
    return {"settings_items": items}


async def on_setting_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["setting_key"] = item_id
    await manager.switch_to(AdminPanelSG.setting_card)


@inject
async def get_setting_card_data(
    dialog_manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    cfg = sheets_settings_config
    key = dialog_manager.dialog_data.get("setting_key") or ""
    copy = setting_card_copy(key, cfg)
    settings = await settings_service.get_sheets_settings()
    current = display_setting_value(key, settings, cfg)
    is_toggle = key == cfg.confirmation_key
    is_interval = key in cfg.interval_keys
    return {
        "emoji": copy.emoji,
        "title": copy.title,
        "description": copy.description,
        "current": current,
        "is_toggle": is_toggle,
        "is_interval": is_interval,
        "has_input": not is_toggle,
        "edit_label": "✏️ Своё значение" if is_interval else "✏️ Изменить",
        "toggle_label": (
            "🔴 Выключить" if settings.require_confirmation else "🟢 Включить"
        ),
        "presets": [(humanize_seconds(p), str(p)) for p in copy.presets],
    }


@inject
async def on_preset_applied(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    settings_service: FromDishka[SettingsService],
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
) -> None:
    cfg = sheets_settings_config
    key = manager.dialog_data.get("setting_key") or ""
    settings = await settings_service.get_sheets_settings()
    before = display_setting_value(key, settings, cfg)
    await settings_service.set(key, item_id)
    after = humanize_seconds(int(item_id))
    await call.answer(f"✅ {before} → {after}", show_alert=True)


@inject
async def on_confirmation_toggled(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
) -> None:
    cfg = sheets_settings_config
    settings = await settings_service.get_sheets_settings()
    enabled = not settings.require_confirmation
    await settings_service.set(cfg.confirmation_key, "1" if enabled else "0")
    await call.answer(
        "🟢 Подтверждение включено" if enabled else "🔴 Подтверждение выключено",
        show_alert=True,
    )


async def on_edit_started(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    manager.dialog_data.pop("input_error", None)
    await manager.switch_to(AdminPanelSG.setting_input)


async def on_back_to_card(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    manager.dialog_data.pop("input_error", None)
    await manager.switch_to(AdminPanelSG.setting_card)


@inject
async def get_setting_input_data(
    dialog_manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    cfg = sheets_settings_config
    key = dialog_manager.dialog_data.get("setting_key") or ""
    copy = setting_card_copy(key, cfg)
    settings = await settings_service.get_sheets_settings()
    error = dialog_manager.dialog_data.get("input_error")
    return {
        "emoji": copy.emoji,
        "title": copy.title,
        "input_hint": copy.input_hint,
        "current": display_setting_value(key, settings, cfg),
        "error_block": f"\n\n{error}" if error else "",
    }


@inject
async def on_setting_input(
    message: Message,
    widget: MessageInput,
    manager: DialogManager,
    settings_service: FromDishka[SettingsService],
    sheets_settings_config: FromDishka[SheetsSettingsConfig],
) -> None:
    cfg = sheets_settings_config
    key = manager.dialog_data.get("setting_key") or ""
    manager.show_mode = ShowMode.EDIT
    try:
        await message.delete()
    except TelegramBadRequest:
        pass

    text = (message.text or "").strip()
    value, error = validate_setting_value(key, text, cfg)
    if error is not None:
        manager.dialog_data["input_error"] = error
        return

    manager.dialog_data.pop("input_error", None)
    await settings_service.set(key, value)
    await manager.switch_to(AdminPanelSG.setting_card)


async def on_dash_refresh(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    await call.answer("🔄")


def build_settings_windows() -> list[Window]:
    return [
        Window(
            Const(
                "<b>⚙️ Настройки</b>\n\n"
                "📡 <b>Планировщик</b> — как часто бот проверяет таблицы\n"
                "🚨 <b>Публикация</b> — пауза на исправление аномалий\n"
                "📊 <b>Чтение таблиц</b> — технические параметры парсера\n\n"
                "Выберите параметр:"
            ),
            Group(
                Select[str](
                    Format("{item[0]}"),
                    id="setting_select",
                    item_id_getter=lambda x: x[1],
                    items="settings_items",
                    on_click=on_setting_selected,
                ),
                id="settings_group",
                width=1,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_sheets_settings", state=AdminPanelSG.main),
            state=AdminPanelSG.sheets_settings,
            getter=get_settings_list_data,
        ),
        Window(
            Format(
                "<b>{emoji} {title}</b>\n\n"
                "{description}\n\n"
                "Текущее значение: <b>{current}</b>"
            ),
            Group(
                Select[str](
                    Format("{item[0]}"),
                    id="setting_preset",
                    item_id_getter=lambda x: x[1],
                    items="presets",
                    on_click=SimpleEventProcessor(on_preset_applied),
                ),
                id="setting_presets",
                width=2,
                when="is_interval",
            ),
            Button(
                Format("{toggle_label}"),
                id="setting_toggle",
                on_click=on_confirmation_toggled,
                when="is_toggle",
            ),
            Button(
                Format("{edit_label}"),
                id="setting_edit",
                on_click=on_edit_started,
                when="has_input",
            ),
            SwitchTo(Const("◀️ Назад"), id="back_card", state=AdminPanelSG.sheets_settings),
            state=AdminPanelSG.setting_card,
            getter=get_setting_card_data,
        ),
        Window(
            Format(
                "<b>{emoji} {title}</b>\n\n"
                "{input_hint}\n\n"
                "Текущее значение: <b>{current}</b>{error_block}"
            ),
            MessageInput(on_setting_input, content_types=["text"]),
            Button(Const("◀️ Назад"), id="back_input", on_click=on_back_to_card),
            state=AdminPanelSG.setting_input,
            getter=get_setting_input_data,
        ),
    ]
