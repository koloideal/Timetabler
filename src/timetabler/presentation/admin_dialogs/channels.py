from typing import Any

from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.widgets.kbd import (
    Button,
    ScrollingGroup,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.config import RevisionsConfig
from timetabler.application.ports import ChannelScheduleSender
from timetabler.application.recipients.channel import ChannelService
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.poller import next_study_day, schedule_today
from timetabler.domain.recipients import ChannelStatus
from timetabler.presentation.admin_dialogs.states import AdminPanelSG


@inject
async def get_channels_list_data(
    dialog_manager: DialogManager,
    channel_service: FromDishka[ChannelService],
    **kwargs: Any,
) -> dict[str, Any]:
    icons = {"pending": "⏳", "approved": "🟢", "disabled": "🔴"}
    channels = await channel_service.list_channels()
    channels_data = [
        (f"{icons.get(c.status, '❔')} {c.title or c.chat_id}", str(c.chat_id))
        for c in channels
    ]
    return {"channels": channels_data, "total_channels": len(channels)}


async def on_channel_selected(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
) -> None:
    manager.dialog_data["selected_channel_id"] = int(item_id)
    await manager.switch_to(AdminPanelSG.channel_detail)


@inject
async def get_channel_detail_data(
    dialog_manager: DialogManager,
    channel_service: FromDishka[ChannelService],
    **kwargs: Any,
) -> dict[str, Any]:
    labels = {"pending": "⏳ Ожидает одобрения", "approved": "🟢 Включён", "disabled": "🔴 Отключён"}
    chat_id = dialog_manager.dialog_data.get("selected_channel_id")
    channel = await channel_service.get_by_id(chat_id) if chat_id else None
    if not channel:
        return {}
    return {
        "chat_id": channel.chat_id,
        "title": channel.title or "—",
        "status": labels.get(channel.status, channel.status),
        "added_at": channel.created_at.strftime("%d.%m.%Y %H:%M"),
        "is_pending": channel.status == ChannelStatus.PENDING,
        "is_approved": channel.status == ChannelStatus.APPROVED,
        "is_disabled": channel.status == ChannelStatus.DISABLED,
    }


@inject
async def on_channel_approve_btn(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    channel_service: FromDishka[ChannelService],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None or call.bot is None:
        return
    await channel_service.approve(chat_id)
    try:
        await call.bot.send_message(chat_id, "✅ Бот подключён — сюда будет приходить расписание.")
    except TelegramAPIError:
        pass
    await call.answer("✅ Канал одобрен")
    await manager.update({})


@inject
async def on_channel_enable(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    channel_service: FromDishka[ChannelService],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None:
        return
    await channel_service.approve(chat_id)
    await call.answer("🟢 Канал включён")
    await manager.update({})


@inject
async def on_channel_disable(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    channel_service: FromDishka[ChannelService],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None:
        return
    await channel_service.disable(chat_id)
    await call.answer("🔴 Канал отключён")
    await manager.update({})


@inject
async def on_channel_schedule(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    schedule_catalog: FromDishka[ScheduleCatalog],
    schedule_sender: FromDishka[ChannelScheduleSender],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None:
        return
    try:
        target = next_study_day(
            schedule_today(revisions_config.update_timezone)
        )
        day = await schedule_catalog.day_schedule(target)
        sent = await schedule_sender.send_channel_schedule(
            chat_id, target, day
        )
    except TelegramAPIError as e:
        await call.answer(f"❌ Не смог отправить: {e.message}", show_alert=True)
        return
    if not sent:
        await call.answer("❌ Нет расписания", show_alert=True)
        return
    await call.answer("✅ Расписание отправлено")


@inject
async def on_channel_delete(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    channel_service: FromDishka[ChannelService],
) -> None:
    chat_id = manager.dialog_data.get("selected_channel_id")
    if chat_id is None:
        return
    if call.bot is not None:
        try:
            await call.bot.leave_chat(chat_id)
        except TelegramAPIError:
            pass
    await channel_service.remove(chat_id)
    await call.answer("🗑 Канал удалён, я вышел из него")
    await manager.switch_to(AdminPanelSG.channels_list)

def build_channel_windows() -> list[Window]:
    return [
        Window(
            Format("<b>📢 Каналы</b>\n\nВсего: {total_channels}"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="channel_select",
                    item_id_getter=lambda x: x[1],
                    items="channels",
                    on_click=on_channel_selected,
                ),
                id="channels_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_channels", state=AdminPanelSG.main),
            state=AdminPanelSG.channels_list,
            getter=get_channels_list_data,
        ),
        Window(
            Format(
                "<b>📢 Канал</b>\n\n"
                "<b>Название:</b> {title}\n"
                "<b>ID:</b> {chat_id}\n"
                "<b>Статус:</b> {status}\n"
                "<b>Добавлен:</b> {added_at}"
            ),
            Button(Const("✅ Одобрить"), id="ch_approve", on_click=on_channel_approve_btn, when="is_pending"),
            Button(Const("🔴 Отключить"), id="ch_disable", on_click=on_channel_disable, when="is_approved"),
            Button(Const("🟢 Включить"), id="ch_enable", on_click=on_channel_enable, when="is_disabled"),
            Button(Const("📅 Отправить расписание"), id="ch_schedule", on_click=on_channel_schedule, when="is_approved"),
            Button(Const("🗑 Удалить"), id="ch_delete", on_click=on_channel_delete),
            SwitchTo(Const("◀️ Назад"), id="back_to_channels", state=AdminPanelSG.channels_list),
            state=AdminPanelSG.channel_detail,
            getter=get_channel_detail_data,
        ),
    ]
