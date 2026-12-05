from aiogram_dialog import DialogManager

from timetabler.application.config import CreatorConfig
from timetabler.domain.users import User


def _is_creator(dialog_manager: DialogManager, config: CreatorConfig) -> bool:
    event_from_user = dialog_manager.middleware_data.get("event_from_user")
    return bool(event_from_user and event_from_user.id == config.creator_id)


def _format_groups(groups: list[int]) -> str:
    return ", ".join(map(str, groups)) if groups else "—"


def _format_teachers(teachers: list[str]) -> str:
    return ", ".join(teachers) if teachers else "—"


def _user_label(user_id: int, username: str | None) -> str:
    return f"@{username}" if username else str(user_id)


def _user_button_label(user: User) -> str:
    label = _user_label(user.user_id, user.username)
    group = (
        str(user.main_group)
        if user.main_group is not None
        else (user.groups[0] if user.groups else None)
    )
    return f"{label} · {group}" if group else label
