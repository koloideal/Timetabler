from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def teacher_follow_callback(teacher: str, subscribed: bool) -> str:
    action = "-" if subscribed else "+"
    return f"tf:{action}:{teacher}"


def teacher_follow_markup(teacher: str, subscribed: bool) -> InlineKeyboardMarkup | None:
    callback = teacher_follow_callback(teacher, subscribed)
    if len(callback.encode()) > 64:
        return None
    label = (
        "🔕 Не следить за преподавателем"
        if subscribed else "🔔 Следить за преподавателем"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=callback)]
        ]
    )


def parse_teacher_follow_callback(data: str) -> tuple[bool, str] | None:
    if not data.startswith("tf:"):
        return None
    try:
        action, teacher = data[3:].split(":", 1)
    except ValueError:
        return None
    if action not in {"+", "-"} or not teacher:
        return None
    return action == "+", teacher
