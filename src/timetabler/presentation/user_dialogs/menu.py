
from aiogram import F
from aiogram_dialog import Dialog, Window
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import (
    Button,
    Multiselect,
    Row,
    ScrollingGroup,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from aiogram_dialog.widgets.widget_event import SimpleEventProcessor

from timetabler.presentation.user_dialogs.browse import (
    get_browse_pick_data,
    on_browse_audience,
    on_browse_day_next,
    on_browse_day_today,
    on_browse_entity,
    on_browse_group,
    on_browse_query_input,
    on_browse_query_reset,
    on_browse_teacher,
)
from timetabler.presentation.user_dialogs.chats import on_my_chats
from timetabler.presentation.user_dialogs.feedback import on_feedback_input
from timetabler.presentation.user_dialogs.schedule_views import (
    get_user_menu_data,
    on_show_today,
    on_show_tomorrow,
    on_toggle_notifications,
)
from timetabler.presentation.user_dialogs.states import UserMenuSG
from timetabler.presentation.user_dialogs.subscriptions import (
    get_pick_main_data,
    get_user_groups_data,
    on_group_toggled,
    on_groups_done,
    on_main_group_cleared,
    on_main_group_picked,
    on_pick_main_done,
)
from timetabler.presentation.user_dialogs.teachers import (
    get_teacher_add_data,
    get_teacher_self_data,
    get_teachers_data,
    on_role_student,
    on_role_teacher,
    on_self_pe_pick,
    on_self_query_input,
    on_self_teacher_pick,
    on_teacher_pick,
    on_teacher_query_input,
    on_teacher_remove,
)


def build_user_menu_dialog() -> Dialog:
    return Dialog(
        Window(
            Const(
                "<b>👋 Добро пожаловать!</b>\n\n"
                "Я присылаю расписание НГАЭК и обновления при изменениях.\n\n"
                "<b>Кто вы?</b>"
            ),
            Button(
                Const("🎓 Учащийся"),
                id="role_student",
                on_click=on_role_student,
            ),
            Button(
                Const("👤 Преподаватель"),
                id="role_teacher",
                on_click=on_role_teacher,
            ),
            state=UserMenuSG.role_pick,
        ),
        Window(
            Format(
                "<b>👤 Ваша фамилия</b>\n\n"
                "Выберите себя кнопкой или <b>напечатайте фамилию</b> — отфильтрую список.\n"
                "<i>Фамилии берутся из расписания, опечатка в одну букву не страшна.</i>",
                when=F["has_index"],
            ),
            Const(
                "<b>👤 Ваша фамилия</b>\n\n"
                "Расписание ещё не загружено — попробуйте позже.",
                when=~F["has_index"],
            ),
            Button(
                Format("{pe_label}"),
                id="pe_self_btn",
                on_click=on_self_pe_pick,
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="self_teacher_sel",
                    item_id_getter=lambda x: x[0],
                    items="candidates",
                    on_click=SimpleEventProcessor(on_self_teacher_pick),
                ),
                id="self_teacher_scroll",
                width=2,
                height=7,
                hide_on_single_page=True,
                when=F["has_candidates"],
            ),
            SwitchTo(
                Const("◀️ Назад"),
                id="self_back_role",
                state=UserMenuSG.role_pick,
                when=F["onboarding"],
            ),
            SwitchTo(
                Const("◀️ Назад"),
                id="self_back",
                state=UserMenuSG.teachers,
                when=~F["onboarding"],
            ),
            MessageInput(on_self_query_input),
            state=UserMenuSG.teacher_self,
            getter=get_teacher_self_data,
        ),
        Window(
            Format(
                "<b>📅 Timetabler</b>\n\n\n"
                "{self_label} {main_group_label}"
                "{curator_block}{watched_block}"
                "{now_block}"
            ),
            Const("\n\n<i>powered by <b>kolo</b></i>"),
            Row(
                Button(Const("📅 Сегодня"), id="u_sched_today", on_click=on_show_today),
                Button(Format("{tomorrow_btn}"), id="u_sched_tomorrow", on_click=on_show_tomorrow),
            ),
            SwitchTo(Const("🔍 Поиск по расписанию"), id="u_browse", state=UserMenuSG.browse),
            Row(
                SwitchTo(Const("🎓 Подписки"), id="u_groups", state=UserMenuSG.groups),
                SwitchTo(Const("👤 Преподаватели"), id="u_teachers", state=UserMenuSG.teachers),
            ),
            Row(
                Button(Const("💬 Чаты"), id="u_chats", on_click=on_my_chats),
                SwitchTo(Const("✉️ Обратная связь"), id="u_feedback", state=UserMenuSG.feedback),
            ),
            Button(Format("{notifications_btn}"), id="u_notify", on_click=on_toggle_notifications),
            state=UserMenuSG.main,
            getter=get_user_menu_data,
        ),
        Window(
            Const(
                "<b>⭐ Курируемая группа</b>\n\n"
                "Если вы куратор — выберите курируемую группу, её занятия "
                "попадут в подсказки. Можно пропустить:",
                when=F["has_groups"] & F["teacher_onboarding"],
            ),
            Const(
                "<b>⭐ Моя группа</b>\n\n"
                "Выберите свою учебную группу — по ней считаются подсказки "
                "(какая пара идёт и что дальше):",
                when=F["has_groups"] & ~F["teacher_onboarding"],
            ),
            Const(
                "<b>⭐ Моя группа</b>\n\n"
                "Расписание ещё не загружено — групп нет. Попробуйте позже.",
                when=~F["has_groups"],
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="main_group_sel",
                    item_id_getter=lambda x: str(x[0]),
                    items="groups",
                    on_click=SimpleEventProcessor(on_main_group_picked),
                ),
                id="main_group_scroll",
                width=3,
                height=8,
                hide_on_single_page=True,
                when=F["has_groups"],
            ),
            Button(
                Const("✖️ Убрать мою группу"),
                id="main_group_clear",
                on_click=on_main_group_cleared,
                when=F["has_main"] & ~F["onboarding"],
            ),
            Button(
                Const("➡️ Пропустить"),
                id="main_next",
                on_click=on_pick_main_done,
                when=F["onboarding"] & F["teacher_onboarding"],
            ),
            Button(
                Const("◀️ Назад"),
                id="main_back",
                on_click=on_pick_main_done,
                when=~F["onboarding"],
            ),
            state=UserMenuSG.pick_main,
            getter=get_pick_main_data,
        ),
        Window(
            Const(
                "<b>👀 Наблюдаемые группы</b>\n\n"
                "Отметьте дополнительные группы — по ним тоже будет "
                "приходить расписание:",
                when=F["has_groups"],
            ),
            Const(
                "<b>👀 Наблюдаемые группы</b>\n\n"
                "Расписание ещё не загружено — групп нет. Попробуйте позже.",
                when=~F["has_groups"],
            ),
            ScrollingGroup(
                Multiselect(
                    Format("✅ {item[0]}"),
                    Format("⬜ {item[0]}"),
                    id="groups_ms",
                    item_id_getter=lambda x: x[1],
                    items="groups",
                    type_factory=str,
                    on_state_changed=on_group_toggled,
                ),
                id="groups_scroll",
                width=3,
                height=7,
                hide_on_single_page=True,
                when=F["has_groups"],
            ),
            SwitchTo(Format("{main_btn}"), id="u_pick_main", state=UserMenuSG.pick_main),
            Button(
                Const("▶️ Продолжить"),
                id="u_groups_continue",
                on_click=on_groups_done,
                when=F["onboarding"],
            ),
            Button(
                Const("◀️ Назад"),
                id="u_groups_back",
                on_click=on_groups_done,
                when=~F["onboarding"],
            ),
            state=UserMenuSG.groups,
            getter=get_user_groups_data,
        ),
        Window(
            Format(
                "<b>👤 Мои преподаватели</b>\n\n"
                "Вы подписаны на преподавателей — при изменении их занятий "
                "вам приходит их расписание.\n\n"
                "Нажмите на преподавателя, чтобы отписаться.",
                when=F["has_teachers"],
            ),
            Const(
                "<b>👤 Мои преподаватели</b>\n\n"
                "Подписки на преподавателей — при изменении их занятий "
                "вам придёт их расписание. Пока подписок нет.",
                when=~F["has_teachers"],
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="teachers_sel",
                    item_id_getter=lambda x: x[0],
                    items="teachers",
                    on_click=SimpleEventProcessor(on_teacher_remove),
                ),
                id="teachers_scroll",
                width=1,
                height=6,
                hide_on_single_page=True,
                when=F["has_teachers"],
            ),
            SwitchTo(Const("➕ Добавить"), id="teacher_add_btn", state=UserMenuSG.teacher_add),
            SwitchTo(
                Format("{self_teacher_label}"),
                id="self_teacher_btn",
                state=UserMenuSG.teacher_self,
            ),
            SwitchTo(Const("◀️ Назад"), id="teachers_back", state=UserMenuSG.main),
            state=UserMenuSG.teachers,
            getter=get_teachers_data,
        ),
        Window(
            Format(
                "<b>➕ Подписка на преподавателя</b>\n\n"
                "💬 <b>Напечатайте фамилию</b> — покажу совпадения кнопками.\n"
                "<i>Опечатка в одну букву не страшна.</i>",
                when=F["has_index"],
            ),
            Const(
                "<b>➕ Подписка на преподавателя</b>\n\n"
                "Расписание ещё не загружено — преподавателей нет. Попробуйте позже.",
                when=~F["has_index"],
            ),
            Format(
                "\n\nПо запросу «{query_safe}» никого не нашлось.",
                when=F["no_matches"],
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="teacher_candidates",
                    item_id_getter=lambda x: x[0],
                    items="candidates",
                    on_click=SimpleEventProcessor(on_teacher_pick),
                ),
                id="teacher_cand_scroll",
                width=1,
                height=7,
                hide_on_single_page=True,
                when=F["has_candidates"],
            ),
            SwitchTo(Const("◀️ Назад"), id="teacher_add_back", state=UserMenuSG.teachers),
            MessageInput(on_teacher_query_input),
            state=UserMenuSG.teacher_add,
            getter=get_teacher_add_data,
        ),
        Window(
            Const(
                "<b>✉️ Обратная связь</b>\n\n"
                "💬 <b>Напишите сообщение автору бота</b> — предложение, "
                "ошибка в расписании, вопрос. Текст, фото, файл — что угодно.\n\n"
                "<i>Сообщение уйдёт автору напрямую.</i>"
            ),
            MessageInput(on_feedback_input),
            SwitchTo(Const("◀️ Назад"), id="feedback_back", state=UserMenuSG.main),
            state=UserMenuSG.feedback,
        ),
        Window(
            Const(
                "<b>🔍 Поиск по расписанию</b>\n\n"
                "Покажу занятия за выбранный день — по группе, "
                "преподавателю или аудитории:"
            ),
            Button(
                Const("🎓 Группа"),
                id="br_group",
                on_click=on_browse_group,
            ),
            Button(
                Const("👤 Преподаватель"),
                id="br_teacher",
                on_click=on_browse_teacher,
            ),
            Button(
                Const("🚪 Аудитория"),
                id="br_audience",
                on_click=on_browse_audience,
            ),
            SwitchTo(Const("◀️ Назад"), id="br_back", state=UserMenuSG.main),
            state=UserMenuSG.browse,
        ),
        Window(
            Format("<b>🔍 {title}</b>\n\n<i>Можно просто напечатать фамилию или номер — отфильтрую кнопки.</i>", when=F["has_entities"]),
            Format(
                "<b>🔍 {title}</b>\n\nПо запросу «{query_safe}» никого не нашлось.",
                when=F["no_matches"],
            ),
            Const(
                "<b>🔍 Поиск по расписанию</b>\n\n"
                "За этот день расписания пока нет.",
                when=~F["no_matches"] & ~F["has_entities"],
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="br_entity_t",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=SimpleEventProcessor(on_browse_entity),
                ),
                id="br_scroll_t",
                width=2,
                height=8,
                hide_on_single_page=True,
                when=F["has_entities"] & F["is_teacher"],
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="br_entity_a",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=SimpleEventProcessor(on_browse_entity),
                ),
                id="br_scroll_a",
                width=3,
                height=8,
                hide_on_single_page=True,
                when=F["has_entities"] & ~F["is_teacher"] & ~F["is_group"],
            ),
            ScrollingGroup(
                Select[str](
                    Format("{item[1]}"),
                    id="br_entity_g",
                    item_id_getter=lambda x: x[0],
                    items="entities",
                    on_click=SimpleEventProcessor(on_browse_entity),
                ),
                id="br_scroll_g",
                width=3,
                height=8,
                hide_on_single_page=True,
                when=F["has_entities"] & F["is_group"],
            ),
            Row(
                Button(
                    Format("{today_btn}"),
                    id="br_day_today",
                    on_click=on_browse_day_today,
                ),
                Button(
                    Format("{next_btn}"),
                    id="br_day_next",
                    on_click=on_browse_day_next,
                ),
            ),
            Button(
                Const("✖ Сбросить фильтр"),
                id="br_query_reset",
                on_click=on_browse_query_reset,
                when=F["has_query"],
            ),
            SwitchTo(
                Const("◀️ Назад"), id="br_pick_back", state=UserMenuSG.browse
            ),
            MessageInput(on_browse_query_input),
            state=UserMenuSG.browse_pick,
            getter=get_browse_pick_data,
        ),
    )
