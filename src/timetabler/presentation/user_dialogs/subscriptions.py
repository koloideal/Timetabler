from typing import Any, cast

from aiogram.types import (
    CallbackQuery,
)
from aiogram_dialog import DialogManager
from aiogram_dialog.api.entities import ChatEvent
from aiogram_dialog.widgets.kbd import (
    Button,
    ManagedMultiselect,
    Select,
)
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
    await manager.switch_to(UserMenuSG.groups)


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
    await manager.switch_to(UserMenuSG.groups)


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
        await manager.switch_to(UserMenuSG.groups)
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
