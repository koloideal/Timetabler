from aiogram_dialog import DialogManager

from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.domain.recipients import GroupChat


def _chat_label(chat: GroupChat) -> str:
    title = chat.title or str(chat.chat_id)
    if not chat.study_groups:
        return f"{title} · ⚠️ не настроена"
    groups = ", ".join(str(g) for g in chat.study_groups)
    return f"{title} · {groups}"

async def _current_chat(
    dialog_manager: DialogManager, group_chat_service: GroupChatService
) -> GroupChat | None:
    chat_id = dialog_manager.dialog_data.get("chat_id")
    if chat_id is None:
        start_data = dialog_manager.start_data
        if isinstance(start_data, dict):
            chat_id = start_data.get("chat_id")
    if chat_id is None:
        return None
    return await group_chat_service.get_by_id(int(chat_id))
