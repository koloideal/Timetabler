import html
from collections.abc import Awaitable, Callable
from typing import Any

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

from timetabler.application.administration.logs import LogEntry, LogFilter, LogsService
from timetabler.presentation.admin_dialogs.states import AdminPanelSG

_LEVEL_ICONS = {
    "DEBUG": "🔍",
    "INFO": "ℹ️",
    "WARNING": "⚠️",
    "ERROR": "❌",
    "CRITICAL": "🔥",
}


def _entry_label(entry: LogEntry) -> str:
    time_part = entry.timestamp[5:16].replace("T", " ")
    icon = _LEVEL_ICONS.get(entry.level, "❓")
    first = entry.first_line.strip().replace("\t", " ")
    if len(first) > 42:
        first = f"{first[:41]}…"
    return f"{icon} {time_part} {first}"


def _entries_snapshot(
    manager: DialogManager, logs: LogsService
) -> tuple[list[LogEntry], LogFilter]:
    flt = LogFilter(manager.dialog_data.get("logs_filter") or LogFilter.ALL.value)
    return logs.entries(flt), flt


@inject
async def get_logs_data(
    dialog_manager: DialogManager,
    logs: FromDishka[LogsService],
    **kwargs: Any,
) -> dict[str, Any]:
    entries, flt = _entries_snapshot(dialog_manager, logs)
    return {
        "entries": [
            (_entry_label(entry), str(index)) for index, entry in enumerate(entries)
        ],
        "has_entries": bool(entries),
        "filter": flt,
        "all_btn": f"{'🟢' if flt == LogFilter.ALL else '⚪'} Все",
        "events_btn": f"{'🟢' if flt == LogFilter.EVENTS else '⚪'} 🎯 События",
        "errors_btn": f"{'🟢' if flt == LogFilter.ERRORS else '⚪'} ⚠️ Ошибки",
    }


def _logs_filter(
    mode: LogFilter,
) -> Callable[[CallbackQuery, Button, DialogManager], Awaitable[None]]:
    async def handler(
        call: CallbackQuery, button: Button, manager: DialogManager
    ) -> None:
        manager.dialog_data["logs_filter"] = mode.value
        await call.answer()
    return handler


@inject
async def on_log_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["selected_log_index"] = int(item_id)
    await manager.switch_to(AdminPanelSG.log_detail)


@inject
async def get_log_detail_data(
    dialog_manager: DialogManager,
    logs: FromDishka[LogsService],
    **kwargs: Any,
) -> dict[str, Any]:
    entries, _ = _entries_snapshot(dialog_manager, logs)
    index = dialog_manager.dialog_data.get("selected_log_index")
    if index is None or not 0 <= int(index) < len(entries):
        return {"detail": "запись не найдена (лог обновился)", "meta": "—"}
    entry = entries[int(index)]
    text = entry.text
    if len(text) > 3300:
        text = f"{text[:3300]}\n… (обрезано)"
    return {
        "meta": (
            f"{html.escape(entry.timestamp[:19])} · {entry.level} · "
            f"{html.escape(entry.logger)}"
        ),
        "detail": html.escape(text) or "—",
    }


async def on_logs_refresh(
    call: CallbackQuery, button: Button, manager: DialogManager
) -> None:
    await call.answer("🔄 Обновлено")


def build_log_windows() -> list[Window]:
    return [
        Window(
            Const("<b>📜 Логи</b>"),
            Const(
                "\n\nСвежие записи сверху. Нажми на запись для полного текста.",
                when="has_entries",
            ),
            Const(
                "\n\nЗаписей нет — либо лог пуст, либо фильтр ничего не поймал.",
                when="not has_entries",
            ),
            Row(
                Button(Format("{all_btn}"), id="log_f_all", on_click=_logs_filter(LogFilter.ALL)),
                Button(Format("{events_btn}"), id="log_f_events", on_click=_logs_filter(LogFilter.EVENTS)),
                Button(Format("{errors_btn}"), id="log_f_errors", on_click=_logs_filter(LogFilter.ERRORS)),
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="log_select",
                    item_id_getter=lambda x: x[1],
                    items="entries",
                    on_click=SimpleEventProcessor(on_log_selected),
                ),
                id="logs_scroll",
                width=1,
                height=9,
                hide_on_single_page=True,
                when="has_entries",
            ),
            Row(
                Button(Const("🔄 Обновить"), id="logs_refresh", on_click=on_logs_refresh),
                SwitchTo(Const("◀️ Назад"), id="back_main_logs", state=AdminPanelSG.main),
            ),
            state=AdminPanelSG.logs,
            getter=get_logs_data,
        ),
        Window(
            Format(
                "<b>📜 Запись лога</b>\n\n"
                "<i>{meta}</i>\n\n"
                "<code>{detail}</code>"
            ),
            SwitchTo(
                Const("◀️ Назад"),
                id="log_detail_back",
                state=AdminPanelSG.logs,
            ),
            state=AdminPanelSG.log_detail,
            getter=get_log_detail_data,
        ),
    ]
