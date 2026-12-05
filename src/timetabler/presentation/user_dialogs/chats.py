
from aiogram.types import (
    CallbackQuery,
)
from aiogram_dialog import DialogManager
from aiogram_dialog.widgets.kbd import (
    Button,
)
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.manageable_chats import ManageableChatsService
from timetabler.presentation.user_dialogs.states import GroupSetupSG


@inject
async def on_my_chats(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    group_chat_service: FromDishka[GroupChatService],
    chats_service: FromDishka[ManageableChatsService],
) -> None:
    chats = await chats_service.manageable_chats(
        group_chat_service, call.from_user.id, force=True
    )
    if len(chats) == 1:
        chat = chats[0]
        state = (
            GroupSetupSG.settings
            if chat.study_groups
            else GroupSetupSG.pick_groups
        )
        await manager.start(state, data={"chat_id": chat.chat_id})
    else:
        await manager.start(GroupSetupSG.chats_list)
