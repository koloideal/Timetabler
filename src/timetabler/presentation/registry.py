from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram_dialog import setup_dialogs

from timetabler.presentation.admin_dialogs import build_admin_panel_dialog
from timetabler.presentation.admin_handlers import new_admin_router
from timetabler.presentation.error_handlers import new_error_router
from timetabler.presentation.group_handlers import new_group_router
from timetabler.presentation.middlewares.activity_stats import ActivityStatsMiddleware
from timetabler.presentation.middlewares.chat_log import ChatLogMiddleware
from timetabler.presentation.middlewares.check_ban import CheckBanMiddleware
from timetabler.presentation.middlewares.reject_not_creator import RejectNotCreatorMiddleware
from timetabler.presentation.middlewares.serialize_user import SerializeUserMiddleware
from timetabler.presentation.user_dialogs import build_group_setup_dialog, build_user_menu_dialog
from timetabler.presentation.user_handlers import new_user_router


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    admin_router = new_admin_router()
    admin_panel_dialog = build_admin_panel_dialog()
    dp.include_routers(
        new_error_router(), new_user_router(), admin_router, new_group_router(),
        admin_panel_dialog, build_user_menu_dialog(), build_group_setup_dialog(),
    )
    admin_router.message.middleware(RejectNotCreatorMiddleware())
    admin_router.callback_query.middleware(RejectNotCreatorMiddleware())
    admin_panel_dialog.callback_query.middleware(RejectNotCreatorMiddleware())
    dp.update.middleware(CheckBanMiddleware())
    dp.update.middleware(SerializeUserMiddleware())
    dp.message.outer_middleware(ChatLogMiddleware())
    dp.message.outer_middleware(ActivityStatsMiddleware())
    dp.callback_query.outer_middleware(ActivityStatsMiddleware())
    setup_dialogs(dp)
    return dp
