from dataclasses import dataclass


@dataclass(frozen=True)
class MessagesConfig:
    update_timezone: str
    rich_message_limit: int = 32000
    weekdays_short: tuple[str, ...] = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
    weekdays_full: tuple[str, ...] = (
        "понедельник", "вторник", "среда", "четверг",
        "пятница", "суббота", "воскресенье",
    )
