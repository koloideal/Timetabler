import logging
from typing import Any, cast

from aiogram import F
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.widgets.kbd import (
    Button,
    ManagedMultiselect,
    Multiselect,
    Row,
    ScrollingGroup,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.config import RevisionsConfig
from timetabler.application.ports.repositories import RevisionReadRepository
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.scheduling.poller import next_study_day, schedule_today
from timetabler.application.scheduling.publishing.deliver_group_chat import DeliverGroupChat
from timetabler.domain.recipients import GroupChatStatus
from timetabler.presentation.telegram.chat_membership import is_chat_admin
from timetabler.presentation.user_dialogs.group_setup_shared import _current_chat
from timetabler.presentation.user_dialogs.states import GroupSetupSG


@inject
async def get_pick_groups_data(
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    revision_service: FromDishka[RevisionReadRepository],
    **kwargs: Any,
) -> dict[str, Any]:
    chat = await _current_chat(dialog_manager, group_chat_service)
    group_ids = await revision_service.latest_group_ids()
    items = [(g, str(g)) for g in group_ids]
    if (
        chat is not None
        and dialog_manager.dialog_data.get("chat_groups_for") != chat.chat_id
    ):
        widget = cast(
            ManagedMultiselect[int], dialog_manager.find("chat_groups_ms")
        )
        widget.widget.set_widget_data(
            dialog_manager,
            [str(g) for g in chat.study_groups if g in group_ids],
        )
        dialog_manager.dialog_data["chat_groups_for"] = chat.chat_id
    return {"groups": items, "has_groups": bool(items)}

@inject
async def on_groups_save(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    deliver_group_chat: FromDishka[DeliverGroupChat],
    revisions_config: FromDishka[RevisionsConfig],
) -> None:
    chat = await _current_chat(dialog_manager, group_chat_service)
    bot = callback.bot
    if chat is None or bot is None or callback.from_user is None:
        await callback.answer("❌ Чат не найден", show_alert=True)
        return
    if not await is_chat_admin(bot, chat.chat_id, callback.from_user.id):
        await callback.answer("❌ Нужны права администратора чата", show_alert=True)
        return

    ms = cast(ManagedMultiselect[int], dialog_manager.find("chat_groups_ms"))
    group_ids = sorted(int(g) for g in ms.get_checked())
    if not group_ids:
        await callback.answer("❌ Выберите хотя бы одну группу", show_alert=True)
        return

    was_active = chat.status == GroupChatStatus.ACTIVE
    updated = await group_chat_service.select_groups(
        chat.chat_id, group_ids, callback.from_user.id
    )
    if updated is None:
        await callback.answer("❌ Чат не найден", show_alert=True)
        return

    if not was_active:
        logger = logging.getLogger(__name__)
        groups_text = ", ".join(str(g) for g in group_ids)
        try:
            await bot.send_message(chat.chat_id, f"✅ Расписание подключено: {groups_text}")
        except TelegramAPIError:
            logger.warning(
                "Cannot notify chat %s about setup", chat.chat_id
            )
        await deliver_group_chat.execute(
            updated,
            next_study_day(schedule_today(revisions_config.update_timezone)),
        )

    await callback.answer("✅ Группы сохранены")
    await dialog_manager.switch_to(GroupSetupSG.settings)


def build_group_pick_windows() -> list[Window]:
    return [
        Window(
            Const(
                "<b>🎓 Группы расписания</b>\n\n"
                "Выберите группы для этого чата:",
                when=F["has_groups"],
            ),
            Const(
                "<b>🎓 Группы расписания</b>\n\n"
                "Расписание ещё не загружено — групп нет. Попробуйте позже.",
                when=~F["has_groups"],
            ),
            ScrollingGroup(
                Multiselect(
                    Format("✅ {item[1]}"),
                    Format("⬜ {item[1]}"),
                    id="chat_groups_ms",
                    item_id_getter=lambda item: item[0],
                    items="groups",
                ),
                id="chat_groups_scroll",
                width=3,
                height=7,
                when=F["has_groups"],
            ),
            Row(
                Button(Const("✅ Сохранить"), id="save_groups", on_click=on_groups_save, when=F["has_groups"]),
                SwitchTo(Const("❌ Отмена"), id="back_settings", state=GroupSetupSG.settings),
            ),
            state=GroupSetupSG.pick_groups,
            getter=get_pick_groups_data,
        ),
    ]
