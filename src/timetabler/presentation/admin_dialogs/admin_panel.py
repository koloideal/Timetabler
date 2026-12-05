
from aiogram_dialog import Dialog, Window
from aiogram_dialog.widgets.kbd import (
    Button,
    Row,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format

from timetabler.presentation.admin_dialogs.broadcast import build_broadcast_windows
from timetabler.presentation.admin_dialogs.channels import (
    build_channel_windows,
)
from timetabler.presentation.admin_dialogs.chats import (
    build_chat_windows,
)
from timetabler.presentation.admin_dialogs.delivery_errors import (
    build_delivery_error_windows,
)
from timetabler.presentation.admin_dialogs.groups import (
    build_group_windows,
)
from timetabler.presentation.admin_dialogs.logs import build_log_windows
from timetabler.presentation.admin_dialogs.schedule import (
    build_schedule_windows,
)
from timetabler.presentation.admin_dialogs.settings import (
    build_settings_windows,
    on_dash_refresh,
)
from timetabler.presentation.admin_dialogs.sheets import (
    build_sheet_windows,
)
from timetabler.presentation.admin_dialogs.states import AdminPanelSG
from timetabler.presentation.admin_dialogs.stats import get_admin_main_data
from timetabler.presentation.admin_dialogs.users import (
    build_user_windows,
)


def build_admin_panel_dialog() -> Dialog:
    return Dialog(
        Window(
            Format(
                "🔧 <b>Админ-панель</b>\n\n"
                "{stats}\n\n"
                "Выберите раздел:"
            ),
            SwitchTo(Const("👥 Пользователи"), id="sec_users", state=AdminPanelSG.users_list),
            Row(
                SwitchTo(Const("📊 Таблицы"), id="sec_sheets", state=AdminPanelSG.sheets_list),
                SwitchTo(Const("🎓 Группы"), id="sec_groups", state=AdminPanelSG.groups_list),
            ),
            SwitchTo(Const("📅 Расписание"), id="sec_schedule", state=AdminPanelSG.schedule_view),
            Row(
                SwitchTo(Const("💬 Чаты"), id="sec_chats", state=AdminPanelSG.chats_list),
                SwitchTo(Const("📢 Каналы"), id="sec_channels", state=AdminPanelSG.channels_list),
            ),
            Row(
                SwitchTo(Const("📣 Рассылка"), id="sec_broadcast", state=AdminPanelSG.bc_menu),
                SwitchTo(Const("⚠️ Ошибки"), id="sec_errors", state=AdminPanelSG.delivery_errors),
            ),
            Row(
                SwitchTo(Const("⚙️ Настройки"), id="sec_settings", state=AdminPanelSG.sheets_settings),
                SwitchTo(Const("📜 Логи"), id="sec_logs", state=AdminPanelSG.logs),
            ),
            Button(Const("🔄 Обновить"), id="dash_refresh", on_click=on_dash_refresh),
            state=AdminPanelSG.main,
            getter=get_admin_main_data,
        ),
        *build_user_windows(),
        *build_delivery_error_windows(),
        *build_chat_windows(),
        *build_channel_windows(),
        *build_group_windows(),
        *build_sheet_windows(),
        *build_settings_windows(),
        *build_schedule_windows(),
        *build_broadcast_windows(AdminPanelSG),
        *build_log_windows(),
    )
