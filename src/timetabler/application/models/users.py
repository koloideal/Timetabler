from dataclasses import dataclass
from datetime import datetime

from timetabler.domain.users import User


@dataclass
class UserDeliveryState:
    user_id: int
    bot_blocked: bool = False


@dataclass
class UserActivity:
    user_id: int
    last_seen_at: datetime | None = None
    button_clicks: int = 0
    start_count: int = 0


@dataclass
class UserAccount:
    user: User
    delivery: UserDeliveryState
    activity: UserActivity
