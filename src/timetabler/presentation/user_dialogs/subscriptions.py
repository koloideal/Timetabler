import html
from typing import Any, cast

from aiogram import F
from aiogram.types import (
    CallbackQuery,
)
from aiogram_dialog import DialogManager, Window
from aiogram_dialog.api.entities import ChatEvent
from aiogram_dialog.widgets.kbd import (
    Button,
    ManagedMultiselect,
    Multiselect,
    ScrollingGroup,
    Select,
    SwitchTo,
)
from aiogram_dialog.widgets.text import Const, Format
from aiogram_dialog.widgets.widget_event import SimpleEventProcessor
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.ports.repositories import UserLookupRepository
from timetabler.application.recipients.study_group import StudyGroupService
from timetabler.application.recipients.user_registry import UserRegistry
from timetabler.application.recipients.user_subscriptions import UserSubscriptionService
from timetabler.application.scheduling.publishing.direct_message_delivery import DirectMessageDeliveryService
from timetabler.domain.users import UserRole
from timetabler.presentation.telegram import TelegramNotifier
from timetabler.presentation.user_dialogs.shared import (
    _onboarding,
)
from timetabler.presentation.user_dialogs.states import UserMenuSG


def _teacher_summary(teachers: list[str]) -> str:
    if not teachers:
        return "нет"
    shown = [html.escape(t) for t in teachers[:3]]
    suffix = f" +{len(teachers) - 3}" if len(teachers) > 3 else ""
    return ", ".join(shown) + suffix


@inject
async def get_subscriptions_data(
    dialog_manager: DialogManager,
    users: FromDishka[UserLookupRepository],
    **kwargs: Any,
) -> dict[str, Any]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await users.get_by_id(event_from_user.id) if event_from_user else None
    main = str(user.main_group) if user and user.main_group is not None else None
    watched_count = 0
    if user:
        watched_count = len({g for g in user.groups if str(g) != main})
    teachers = sorted(user.teachers, key=str.lower) if user else []
    can_self_teacher = bool(
        user and (user.role == UserRole.TEACHER or user.self_teacher)
    )
    return {
        "main_summary": f"<b>{main}</b>" if main else "не выбрана",
        "watched_summary": str(watched_count) if watched_count else "нет",
        "teachers_summary": _teacher_summary(teachers),
        "main_btn": (
            f"⭐ Моя группа: {main}" if main else "⭐ Выбрать мою группу"
        ),
        "self_teacher_label": (
            f"👤 Я — {user.self_teacher}"
            if user and user.self_teacher else "👤 Я — преподаватель"
        ),
        "can_self_teacher": can_self_teacher,
    }


@inject
async def get_pick_main_data(
    dialog_manager: DialogManager,
    users: FromDishka[UserLookupRepository],
    study_group_service: FromDishka[StudyGroupService],
    **kwargs: Any,
) -> dict[str, Any]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await users.get_by_id(event_from_user.id) if event_from_user else None
    groups = await study_group_service.list_groups()
    onboarding = _onboarding(dialog_manager)
    return {
        "groups": [(g.group_id, str(g.group_id)) for g in groups],
        "has_groups": bool(groups),
        "has_main": (
            dialog_manager.dialog_data.get("pending_main") is not None
            if onboarding
            else user is not None and user.main_group is not None
        ),
        "onboarding": onboarding,
        "teacher_onboarding": (
            onboarding
            and dialog_manager.dialog_data.get("pending_role") == "teacher"
        ),
    }


@inject
async def on_main_group_picked(
    call: CallbackQuery,
    widget: Select[str],
    manager: DialogManager,
    item_id: str,
    users: FromDishka[UserLookupRepository],
    subscriptions: FromDishka[UserSubscriptionService],
    registry: FromDishka[UserRegistry],
    direct_delivery: FromDishka[DirectMessageDeliveryService],
    notifier: FromDishka[TelegramNotifier],
) -> None:
    if _onboarding(manager):
        manager.dialog_data["pending_main"] = int(item_id)
        await _finish_onboarding(call, manager, registry, notifier)
        await manager.switch_to(UserMenuSG.main)
        return
    before = await users.get_by_id(call.from_user.id)
    if (
        before is not None
        and before.main_group is not None
        and before.main_group != int(item_id)
    ):
        await direct_delivery.drop_group_messages(
            call.from_user.id, before.main_group
        )
    await subscriptions.set_main_group(call.from_user.id, int(item_id))
    await call.answer(f"⭐ Ваша группа — {item_id}")
    await manager.switch_to(UserMenuSG.subscriptions)


@inject
async def on_main_group_cleared(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    users: FromDishka[UserLookupRepository],
    subscriptions: FromDishka[UserSubscriptionService],
    direct_delivery: FromDishka[DirectMessageDeliveryService],
) -> None:
    if _onboarding(manager):
        manager.dialog_data.pop("pending_main", None)
        await call.answer("⭐ Своя группа убрана")
        return
    before = await users.get_by_id(call.from_user.id)
    if before is not None and before.main_group is not None:
        await direct_delivery.drop_group_messages(
            call.from_user.id, before.main_group
        )
    await subscriptions.set_main_group(call.from_user.id, None)
    await call.answer("⭐ Своя группа убрана")
    await manager.switch_to(UserMenuSG.subscriptions)


@inject
async def get_user_groups_data(
    dialog_manager: DialogManager,
    users: FromDishka[UserLookupRepository],
    study_group_service: FromDishka[StudyGroupService],
    **kwargs: Any,
) -> dict[str, Any]:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    user = await users.get_by_id(event_from_user.id) if event_from_user else None
    onboarding = _onboarding(dialog_manager)
    if onboarding:
        pending_main = dialog_manager.dialog_data.get("pending_main")
        main = str(pending_main) if pending_main is not None else None
        subscribed = set(dialog_manager.dialog_data.get("pending_groups", ()))
    else:
        main = str(user.main_group) if user and user.main_group is not None else None
        subscribed = {str(g) for g in user.groups} if user else set()

    groups = await study_group_service.list_groups()
    items = [g for g in groups if str(g.group_id) != main]
    widget = cast(
        ManagedMultiselect[str], dialog_manager.find("groups_ms")
    )
    widget.widget.set_widget_data(
        dialog_manager,
        [str(g.group_id) for g in items if str(g.group_id) in subscribed],
    )

    return {
        "groups": [(str(g.group_id), str(g.group_id)) for g in items],
        "has_groups": bool(groups),
        "main_btn": (
            f"⭐ Моя группа: {main}" if main else "⭐ Выбрать свою группу"
        ),
        "onboarding": onboarding,
    }


@inject
async def on_group_toggled(
    event: ChatEvent,
    widget: ManagedMultiselect[str],
    manager: DialogManager,
    item_id: str,
    subscriptions: FromDishka[UserSubscriptionService],
    direct_delivery: FromDishka[DirectMessageDeliveryService],
) -> None:
    checked = widget.is_checked(item_id)
    if _onboarding(manager):
        pending = set(manager.dialog_data.get("pending_groups", ()))
        pending.discard(item_id)
        if checked:
            pending.add(item_id)
        manager.dialog_data["pending_groups"] = sorted(pending)
        return
    event_from_user = manager.middleware_data.get("event_from_user")
    if event_from_user is None:
        return
    if not checked:
        await direct_delivery.drop_group_messages(
            event_from_user.id, int(item_id)
        )
    await subscriptions.set_group_membership(event_from_user.id, int(item_id), checked)


async def _finish_onboarding(
    call: CallbackQuery,
    manager: DialogManager,
    registry: UserRegistry,
    notifier: TelegramNotifier,
) -> None:
    user = await registry.complete_onboarding(
        call.from_user.id,
        call.from_user.username,
        main_group=manager.dialog_data.get("pending_main"),
        groups=[int(g) for g in manager.dialog_data.get("pending_groups", [])],
        role=UserRole(manager.dialog_data.get("pending_role") or UserRole.STUDENT.value),
        self_teacher=manager.dialog_data.get("pending_self_teacher"),
    )
    if user is not None:
        await notifier.notify_new_user(user)
    manager.dialog_data["onboarding_done"] = True


@inject
async def on_pick_main_done(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    study_group_service: FromDishka[StudyGroupService],
    registry: FromDishka[UserRegistry],
    notifier: FromDishka[TelegramNotifier],
) -> None:
    if not _onboarding(manager):
        await manager.switch_to(UserMenuSG.subscriptions)
        return
    if (
        manager.dialog_data.get("pending_role") != "teacher"
        and manager.dialog_data.get("pending_main") is None
        and await study_group_service.list_groups()
    ):
        await call.answer(
            "⭐ Сначала выберите свою группу", show_alert=True
        )
        return
    await _finish_onboarding(call, manager, registry, notifier)
    await manager.switch_to(UserMenuSG.main)


@inject
async def on_groups_done(
    call: CallbackQuery,
    button: Button,
    manager: DialogManager,
    registry: FromDishka[UserRegistry],
    study_group_service: FromDishka[StudyGroupService],
    notifier: FromDishka[TelegramNotifier],
) -> None:
    if _onboarding(manager):
        if (
            manager.dialog_data.get("pending_main") is None
            and manager.dialog_data.get("pending_role") != "teacher"
            and await study_group_service.list_groups()
        ):
            await call.answer(
                "⭐ Сначала выберите свою группу", show_alert=True
            )
            await manager.switch_to(UserMenuSG.pick_main)
            return
        await _finish_onboarding(call, manager, registry, notifier)
        await manager.switch_to(UserMenuSG.main)
        return
    await manager.switch_to(UserMenuSG.subscriptions)


def build_subscription_windows() -> list[Window]:
    return [
        Window(
            Format(
                "<b>⭐ Подписки</b>\n\n"
                "Моя группа: {main_summary}\n"
                "Наблюдаемые группы: {watched_summary}\n"
                "Преподаватели: {teachers_summary}"
            ),
            SwitchTo(Format("{main_btn}"), id="sub_main", state=UserMenuSG.pick_main),
            SwitchTo(Const("🎓 Наблюдаемые группы"), id="sub_groups", state=UserMenuSG.groups),
            SwitchTo(Const("👤 Преподаватели"), id="sub_teachers", state=UserMenuSG.teachers),
            SwitchTo(
                Format("{self_teacher_label}"),
                id="sub_self_teacher",
                state=UserMenuSG.teacher_self,
                when=F["can_self_teacher"],
            ),
            SwitchTo(Const("◀️ Назад"), id="sub_back", state=UserMenuSG.main),
            state=UserMenuSG.subscriptions,
            getter=get_subscriptions_data,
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
    ]
