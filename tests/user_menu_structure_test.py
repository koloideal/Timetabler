from aiogram_dialog.dialog import Dialog
from aiogram.fsm.state import State
from timetabler.presentation.user_dialogs import build_user_menu_dialog
from timetabler.presentation.user_dialogs.states import UserMenuSG


def _widgets(widget):
    yield widget
    for child in getattr(widget, "buttons", ()) or ():
        yield from _widgets(child)


def _by_id(dialog: Dialog, state: State):
    return {
        widget.widget_id: widget
        for widget in _widgets(dialog.windows[state].keyboard)
        if getattr(widget, "widget_id", None)
    }


def test_main_menu_has_single_subscriptions_entrypoint() -> None:
    dialog = build_user_menu_dialog()
    buttons = _by_id(dialog, UserMenuSG.main)

    assert "u_teachers" not in buttons
    assert buttons["u_groups"].state == UserMenuSG.subscriptions


def test_subscriptions_hub_contains_group_teacher_and_identity_sections() -> None:
    dialog = build_user_menu_dialog()
    buttons = _by_id(dialog, UserMenuSG.subscriptions)

    assert buttons["sub_main"].state == UserMenuSG.pick_main
    assert buttons["sub_groups"].state == UserMenuSG.groups
    assert buttons["sub_teachers"].state == UserMenuSG.teachers
    assert buttons["sub_self_teacher"].state == UserMenuSG.teacher_self
    assert buttons["sub_back"].state == UserMenuSG.main


def test_teacher_unsubscribe_has_explicit_confirmation_state() -> None:
    dialog = build_user_menu_dialog()
    buttons = _by_id(dialog, UserMenuSG.teacher_remove_confirm)

    assert "teacher_remove_yes" in buttons
    assert "teacher_remove_no" in buttons
