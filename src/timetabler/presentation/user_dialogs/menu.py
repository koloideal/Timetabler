
from aiogram_dialog import Dialog

from timetabler.presentation.user_dialogs.browse import build_browse_windows
from timetabler.presentation.user_dialogs.feedback import build_feedback_windows
from timetabler.presentation.user_dialogs.schedule_views import (
    build_schedule_view_windows,
)
from timetabler.presentation.user_dialogs.subscriptions import build_subscription_windows
from timetabler.presentation.user_dialogs.teachers import build_teacher_windows


def build_user_menu_dialog() -> Dialog:
    return Dialog(
        *build_teacher_windows(),
        *build_schedule_view_windows(),
        *build_subscription_windows(),
        *build_feedback_windows(),
        *build_browse_windows(),
    )
