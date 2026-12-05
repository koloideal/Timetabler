
from aiogram_dialog import Dialog, Window
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import (
    Button,
    Calendar,
    Row,
    ScrollingGroup,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from aiogram_dialog.widgets.widget_event import SimpleEventProcessor

from timetabler.presentation.admin_dialogs.broadcast import build_broadcast_windows
from timetabler.presentation.admin_dialogs.channels import (
    get_channel_detail_data,
    get_channels_list_data,
    on_channel_approve_btn,
    on_channel_delete,
    on_channel_disable,
    on_channel_enable,
    on_channel_schedule,
    on_channel_selected,
)
from timetabler.presentation.admin_dialogs.chats import (
    get_chat_detail_data,
    get_chat_log_data,
    get_chats_list_data,
    on_chat_delete_confirm,
    on_chat_log_export,
    on_chat_log_newer,
    on_chat_log_older,
    on_chat_log_open,
    on_chat_selected,
    on_chat_toggle,
)
from timetabler.presentation.admin_dialogs.delivery_errors import (
    _errors_filter,
    get_delivery_errors_data,
    get_error_detail_data,
    on_error_delete,
    on_error_selected,
    on_error_user,
)
from timetabler.presentation.admin_dialogs.groups import (
    get_group_detail_data,
    get_group_users_data,
    get_groups_list_data,
    on_edit_group_alias_input,
    on_group_alias_clear,
    on_group_delete_confirm,
    on_group_selected,
)
from timetabler.presentation.admin_dialogs.schedule import (
    get_schedule_view_data,
    on_revision_approve_day,
    on_revision_reject_day,
    on_schedule_all_groups,
    on_schedule_date_selected,
    on_schedule_group_selected,
    on_schedule_today,
    on_schedule_tomorrow,
    on_xlsx_selected,
)
from timetabler.presentation.admin_dialogs.settings import (
    get_setting_input_data,
    get_sheets_settings_data,
    on_dash_refresh,
    on_reparse_day,
    on_resend_day,
    on_setting_input,
    on_setting_selected,
)
from timetabler.presentation.admin_dialogs.sheets import (
    get_sheet_detail_data,
    get_sheets_list_data,
    on_sheet_clear,
    on_sheet_id_input,
    on_weekday_selected,
)
from timetabler.presentation.admin_dialogs.states import AdminPanelSG
from timetabler.presentation.admin_dialogs.stats import get_admin_main_data
from timetabler.presentation.admin_dialogs.users import (
    _cycle_option,
    _user_filters,
    _user_sorts,
    get_user_detail_data,
    get_users_list_data,
    get_xlsx_recipients_data,
    on_ban_toggle,
    on_detail_back,
    on_user_delete,
    on_user_message_input,
    on_user_search_input,
    on_user_search_reset,
    on_user_selected,
    on_xlsx_toggle,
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
            SwitchTo(Const("⚙️ Настройки"), id="sec_settings", state=AdminPanelSG.sheets_settings),
            Button(Const("🔄 Обновить"), id="dash_refresh", on_click=on_dash_refresh),
            state=AdminPanelSG.main,
            getter=get_admin_main_data,
        ),
        Window(
            Format(
                "<b>👥 Пользователи</b>\n\nВсего: {total_users}\n\n"
                "💬 Напечатайте username или ID — отфильтрую список."
            ),
            Format("\n\n🔍 Поиск: <i>{query}</i>", when="has_query"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="user_select",
                    item_id_getter=lambda x: x[1],
                    items="users",
                    on_click=on_user_selected,
                ),
                id="users_scroll",
                width=1,
                height=5,
                hide_on_single_page=True,
            ),
            Button(
                Format("{sort_btn}"),
                id="users_sort",
                on_click=_cycle_option("users_sort", _user_sorts()),
            ),
            Button(
                Format("{filter_btn}"),
                id="users_filter",
                on_click=_cycle_option("users_filter", _user_filters()),
            ),
            Button(
                Const("✖️ Сброс поиска"),
                id="user_search_reset",
                on_click=on_user_search_reset,
                when="has_query",
            ),
            SwitchTo(
                Const("📊 XLSX-получатели"),
                id="xlsx_recipients_open",
                state=AdminPanelSG.xlsx_recipients,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_users", state=AdminPanelSG.main),
            MessageInput(on_user_search_input, content_types=["text"]),
            state=AdminPanelSG.users_list,
            getter=get_users_list_data,
        ),
        Window(
            Format("<b>📊 XLSX-получатели</b>\n\nВсего: {total}"),
            Const(
                "\n\nЭтим людям при выходе расписания уходит xlsx-файл.",
                when="has_recipients",
            ),
            Const(
                "\n\nСписок пуст — включайте «📊 XLSX-рассылка» в карточке "
                "пользователя.",
                when="not has_recipients",
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="xlsx_recipient_select",
                    item_id_getter=lambda x: x[1],
                    items="users",
                    on_click=on_user_selected,
                ),
                id="xlsx_recipients_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
                when="has_recipients",
            ),
            SwitchTo(Const("◀️ Назад"), id="back_users_xlsx", state=AdminPanelSG.users_list),
            state=AdminPanelSG.xlsx_recipients,
            getter=get_xlsx_recipients_data,
        ),
        Window(
            Format(
                "<b>👤 {username}</b>  <code>{user_id}</code>\n\n"
                "<b>Роль:</b> {role}\n"
                "<b>Статус:</b> {ban_status}\n"
                "<b>Уведомления:</b> {notify_status}\n\n"
                "<b>Регистрация:</b> {registered_at}\n"
                "<b>Активность:</b> {last_seen}\n"
                "<b>🖱 Кнопки:</b> {button_clicks} · <b>▶️ /start:</b> {start_count}\n\n"
                "<b>Группы:</b> {groups}\n"
                "<b>Преподаватели:</b> {teachers}"
            ),
            Button(
                Format("{ban_button_text}"),
                id="ban_toggle",
                on_click=on_ban_toggle,
                when="can_ban",
            ),
            Button(
                Format("{xlsx_button_text}"),
                id="xlsx_toggle",
                on_click=on_xlsx_toggle,
            ),
            Row(
                SwitchTo(Const("✉️ Написать"), id="user_write", state=AdminPanelSG.user_message_input),
                SwitchTo(
                    Const("🗑 Удалить"),
                    id="user_delete",
                    state=AdminPanelSG.user_del_confirm,
                    when="can_delete",
                ),
            ),
            Button(Const("◀️ Назад"), id="back_to_list", on_click=on_detail_back),
            state=AdminPanelSG.user_detail,
            getter=get_user_detail_data,
        ),
        Window(
            Format(
                "<b>🗑 Удалить пользователя</b>\n\n"
                "Удалить {username} ({user_id})?\n\n"
                "Запись будет удалена безвозвратно — при следующем визите "
                "пользователь зарегистрируется заново."
            ),
            Button(
                Const("🗑 Да, удалить"),
                id="user_delete_confirm",
                on_click=on_user_delete,
            ),
            SwitchTo(Const("◀️ Отмена"), id="user_delete_cancel", state=AdminPanelSG.user_detail),
            state=AdminPanelSG.user_del_confirm,
            getter=get_user_detail_data,
        ),
        Window(
            Const("<b>⚠️ Ошибки доставки</b>"),
            Const(
                "\n\nПоследние ошибки при рассылке расписания.",
                when="has_errors",
            ),
            Const(
                "\n\nОшибок нет — всё доставляется. 🎉",
                when="not has_errors",
            ),
            Button(Format("{all_btn}"), id="err_f_all", on_click=_errors_filter("all")),
            Row(
                Button(Format("{blocked_btn}"), id="err_f_blocked", on_click=_errors_filter("blocked")),
                Button(Format("{other_btn}"), id="err_f_other", on_click=_errors_filter("other")),
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="delivery_error_select",
                    item_id_getter=lambda x: x[1],
                    items="errors",
                    on_click=SimpleEventProcessor(on_error_selected),
                ),
                id="delivery_errors_scroll",
                width=1,
                height=8,
                hide_on_single_page=True,
                when="has_errors",
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_errors", state=AdminPanelSG.main),
            state=AdminPanelSG.delivery_errors,
            getter=get_delivery_errors_data,
        ),
        Window(
            Format(
                "<b>⚠️ Ошибка доставки</b>\n\n"
                "<b>Когда:</b> {when}\n"
                "<b>День расписания:</b> {day}\n"
                "<b>Куда:</b> {kind} · <code>{chat_id}</code>\n"
                "<b>Пользователь:</b> {user_label}\n\n"
                "<b>Ошибка:</b>\n<code>{error}</code>"
            ),
            Button(
                Const("👤 К пользователю"),
                id="err_to_user",
                on_click=on_error_user,
                when="has_user",
            ),
            Button(
                Const("🗑 Удалить запись"),
                id="err_delete",
                on_click=on_error_delete,
            ),
            SwitchTo(
                Const("◀️ Назад"),
                id="err_detail_back",
                state=AdminPanelSG.delivery_errors,
            ),
            state=AdminPanelSG.delivery_error_detail,
            getter=get_error_detail_data,
        ),
        Window(
            Const(
                "<b>✉️ Сообщение пользователю</b>\n\n"
                "💬 <b>Пришлите сообщение</b> — текст, фото, файл. "
                "Оно уйдёт пользователю от имени бота."
            ),
            MessageInput(on_user_message_input),
            SwitchTo(Const("◀️ Назад"), id="back_user_detail_msg", state=AdminPanelSG.user_detail),
            state=AdminPanelSG.user_message_input,
        ),
        Window(
            Format("<b>💬 Чаты</b>\n\nВсего: {total_chats}"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="chat_select",
                    item_id_getter=lambda x: x[1],
                    items="chats",
                    on_click=on_chat_selected,
                ),
                id="chats_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_chats", state=AdminPanelSG.main),
            state=AdminPanelSG.chats_list,
            getter=get_chats_list_data,
        ),
        Window(
            Format(
                "<b>💬 Чат</b>\n\n"
                "<b>Название:</b> {title}\n"
                "<b>ID:</b> {chat_id}\n"
                "<b>Статус:</b> {status}\n"
                "<b>Группы:</b> {groups}\n"
                "<b>Закреп:</b> {pin}\n"
                "<b>Добавлен:</b> {added_at}"
            ),
            Button(Const("🔴 Выключить"), id="chat_disable", on_click=on_chat_toggle, when="is_active"),
            Button(Const("🟢 Включить"), id="chat_enable", on_click=on_chat_toggle, when="can_enable"),
            Row(
                Button(Const("📜 Лог"), id="chat_log_open", on_click=on_chat_log_open),
                SwitchTo(Const("🗑 Удалить"), id="chat_delete", state=AdminPanelSG.chat_del_confirm),
            ),
            SwitchTo(Const("◀️ Назад"), id="back_to_chats", state=AdminPanelSG.chats_list),
            state=AdminPanelSG.chat_detail,
            getter=get_chat_detail_data,
        ),
        Window(
            Format(
                "<b>📜 Лог · {chat_title}</b>\n\n"
                "<b>Всего сообщений:</b> {total}\n"
                "<b>Страница:</b> {page}\n\n"
                "Выберите страницу и нажмите «📤 HTML» — пришлю файл с перепиской."
            ),
            Row(
                Button(Const("⏪ Старее"), id="chat_log_older", on_click=on_chat_log_older, when="has_older"),
                Button(Const("Новее ⏩"), id="chat_log_newer", on_click=on_chat_log_newer, when="has_newer"),
            ),
            Button(Const("📤 HTML"), id="chat_log_export", on_click=on_chat_log_export, when="has_messages"),
            SwitchTo(Const("◀️ Назад"), id="back_chat_detail_log", state=AdminPanelSG.chat_detail),
            state=AdminPanelSG.chat_log,
            getter=get_chat_log_data,
        ),
        Window(
            Format(
                "<b>🗑 Удаление чата</b>\n\n"
                "Удалить чат «{title}» ({chat_id})?\n\n"
                "⚠️ <i>Бот выйдет из чата, расписание туда приходить перестанет.</i>"
            ),
            Row(
                Button(Const("✅ Да, удалить"), id="confirm_del_chat", on_click=on_chat_delete_confirm),
                SwitchTo(Const("❌ Отмена"), id="back_chat_detail_del", state=AdminPanelSG.chat_detail),
            ),
            state=AdminPanelSG.chat_del_confirm,
            getter=get_chat_detail_data,
        ),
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
        Window(
            Format("<b>🎓 Группы</b>\n\nВсего: {total_groups}"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="group_select",
                    item_id_getter=lambda x: x[1],
                    items="groups",
                    on_click=on_group_selected,
                ),
                id="groups_scroll",
                width=3,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_groups", state=AdminPanelSG.main),
            state=AdminPanelSG.groups_list,
            getter=get_groups_list_data,
        ),
        Window(
            Format(
                "<b>🎓 Группа {group_id}</b>\n\n"
                "<b>Алиас:</b> {alias}\n"
                "<b>Создана:</b> {created_at}"
            ),
            SwitchTo(Const("👥 Подписчики"), id="group_users", state=AdminPanelSG.group_users),
            SwitchTo(Const("✏️ Изменить алиас"), id="edit_alias", state=AdminPanelSG.group_alias_edit, when="is_creator"),
            SwitchTo(Const("🗑 Удалить группу"), id="del_group", state=AdminPanelSG.group_del_confirm, when="is_creator"),
            SwitchTo(Const("◀️ Назад"), id="back_groups", state=AdminPanelSG.groups_list),
            state=AdminPanelSG.group_detail,
            getter=get_group_detail_data,
        ),
        Window(
            Format("<b>🎓 Группа {group_id}</b>\n\nПодписчиков: {total_users}"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="group_user_select",
                    item_id_getter=lambda x: x[1],
                    items="users",
                    on_click=on_user_selected,
                ),
                id="group_users_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_group_detail_users", state=AdminPanelSG.group_detail),
            state=AdminPanelSG.group_users,
            getter=get_group_users_data,
        ),
        Window(
            Format(
                "<b>🗑 Удаление группы</b>\n\n"
                "Удалить группу {group_id}?\n\n"
                "<blockquote><b>ID:</b> {group_id}\n<b>Алиас:</b> {alias}</blockquote>\n\n"
                "⚠️ <i>Действие необратимо</i>"
            ),
            Row(
                Button(Const("✅ Да, удалить"), id="confirm_del_group", on_click=on_group_delete_confirm),
                SwitchTo(Const("❌ Отмена"), id="back_group_detail", state=AdminPanelSG.group_detail),
            ),
            state=AdminPanelSG.group_del_confirm,
            getter=get_group_detail_data,
        ),
        Window(
            Format(
                "<b>🎓 Группа {group_id}</b>\n\n"
                "<b>Текущий алиас:</b> {alias}\n\n"
                "💬 <b>Введите новый алиас</b>:\n"
                "<i>(максимум {max_alias} символов)</i>"
            ),
            MessageInput(on_edit_group_alias_input, content_types=["text"]),
            Button(Const("🗑 Без алиаса"), id="clear_alias", on_click=on_group_alias_clear),
            SwitchTo(Const("◀️ Назад"), id="back_group_detail_alias", state=AdminPanelSG.group_detail),
            state=AdminPanelSG.group_alias_edit,
            getter=get_group_detail_data,
        ),
        Window(
            Const("<b>📊 Таблицы</b>\n\nВыберите день недели:"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="sheet_select",
                    item_id_getter=lambda x: x[1],
                    items="sheets",
                    on_click=on_weekday_selected,
                ),
                id="sheets_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_sheets", state=AdminPanelSG.main),
            state=AdminPanelSG.sheets_list,
            getter=get_sheets_list_data,
        ),
        Window(
            Format(
                "<b>📊 Таблица · {weekday_name}</b>\n\n"
                "<b>ID:</b> {spreadsheet_id}\n"
                "<b>Шапка:</b> {last_header}"
            ),
            SwitchTo(Const("✏️ Задать ID"), id="set_sheet_id", state=AdminPanelSG.sheet_set_input),
            Button(Const("🗑 Очистить ID"), id="clear_sheet_id", on_click=on_sheet_clear, when="has_id"),
            SwitchTo(Const("◀️ Назад"), id="back_sheets", state=AdminPanelSG.sheets_list),
            state=AdminPanelSG.sheet_detail,
            getter=get_sheet_detail_data,
        ),
        Window(
            Format(
                "<b>📊 Таблица · {weekday_name}</b>\n\n"
                "💬 <b>Введите ID таблицы или ссылку</b>:\n"
                "<i>docs.google.com/spreadsheets/d/&lt;ID&gt;/edit</i>"
            ),
            MessageInput(on_sheet_id_input, content_types=["text"]),
            SwitchTo(Const("◀️ Назад"), id="back_sheet_detail", state=AdminPanelSG.sheet_detail),
            state=AdminPanelSG.sheet_set_input,
            getter=get_sheet_detail_data,
        ),
        Window(
            Const("<b>⚙️ Настройки</b>\n\nВыберите параметр:"),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="setting_select",
                    item_id_getter=lambda x: x[1],
                    items="settings_items",
                    on_click=SimpleEventProcessor(on_setting_selected),
                ),
                id="settings_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
            ),
            SwitchTo(Const("◀️ Назад"), id="back_sheets_settings", state=AdminPanelSG.main),
            state=AdminPanelSG.sheets_settings,
            getter=get_sheets_settings_data,
        ),
        Window(
            Format(
                "<b>⚙️ {setting_label}</b>\n\n"
                "💬 <b>Введите новое значение</b>:"
            ),
            MessageInput(on_setting_input, content_types=["text"]),
            SwitchTo(Const("◀️ Назад"), id="back_setting", state=AdminPanelSG.sheets_settings),
            state=AdminPanelSG.setting_input,
            getter=get_setting_input_data,
        ),
        Window(
            Const(
                "<b>📅 Расписание</b>\n\n"
                "Выберите дату:"
            ),
            Calendar(id="schedule_cal", on_click=on_schedule_date_selected),
            Row(
                Button(Const("📅 Сегодня"), id="sched_today", on_click=on_schedule_today),
                Button(Const("📅 Завтра"), id="sched_tomorrow", on_click=on_schedule_tomorrow),
            ),
            SwitchTo(Const("◀️ Назад"), id="back_main_sched", state=AdminPanelSG.main),
            state=AdminPanelSG.schedule_view,
        ),
        Window(
            Format(
                "<b>📅 Расписание</b>\n\n"
                "<b>День:</b> {schedule_date}\n"
                "<b>Групп:</b> {groups}\n"
                "<b>Пар:</b> {lessons}\n"
                "<b>Ревизия:</b> {revision_status}\n\n"
                "Выберите группу для просмотра:"
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[0]}"),
                    id="schedule_group_select",
                    item_id_getter=lambda x: x[1],
                    items="schedule_groups",
                    on_click=SimpleEventProcessor(on_schedule_group_selected),
                ),
                id="schedule_groups_scroll",
                width=3,
                height=7,
                hide_on_single_page=True,
                when="has_schedule",
            ),
            Row(
                Button(
                    Const("👥 Все группы"), id="sched_all_groups",
                    on_click=on_schedule_all_groups, when="has_schedule",
                ),
                Button(Const("📤 XLSX"), id="xlsx_selected", on_click=on_xlsx_selected),
            ),
            Row(
                Button(
                    Const("✅ Аппрув"), id="rev_approve_day",
                    on_click=on_revision_approve_day, when="has_pending",
                ),
                Button(
                    Const("❌ Реджект"), id="rev_reject_day",
                    on_click=on_revision_reject_day, when="has_pending",
                ),
            ),
            Row(
                Button(
                    Const("📤 Дослать всем"), id="resend_day",
                    on_click=on_resend_day, when="has_schedule",
                ),
                Button(Const("🔄 Перепарсить"), id="reparse_day", on_click=on_reparse_day),
            ),
            SwitchTo(Const("◀️ Назад"), id="back_to_calendar", state=AdminPanelSG.schedule_view),
            state=AdminPanelSG.schedule_day,
            getter=get_schedule_view_data,
        ),
        *build_broadcast_windows(AdminPanelSG),
    )
