from aiogram_dialog import Dialog

from timetabler.presentation.user_dialogs.group_setup_chats import (
    build_add_chat_windows,
    build_chat_list_windows,
)
from timetabler.presentation.user_dialogs.group_setup_groups import build_group_pick_windows
from timetabler.presentation.user_dialogs.group_setup_settings import build_group_settings_windows


def build_group_setup_dialog() -> Dialog:
    return Dialog(
        *build_chat_list_windows(),
        *build_group_pick_windows(),
        *build_group_settings_windows(),
        *build_add_chat_windows(),
    )
