from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class SubgroupMode(StrEnum):
    ALL = "a"
    FIRST = "1"
    SECOND = "2"


class UserRole(StrEnum):
    STUDENT = "student"
    TEACHER = "teacher"


@dataclass
class User:
    user_id: int
    username: str | None
    is_banned: bool
    notifications_enabled: bool
    groups: list[int]
    created_at: datetime
    subgroup_modes: dict[int, SubgroupMode] = field(default_factory=dict)
    role: UserRole | None = None
    self_teacher: str | None = None
    pin_enabled: bool = False
    pinned_message_ids: list[int] = field(default_factory=list)
    main_group: int | None = None
    last_seen_at: datetime | None = None
    bot_blocked: bool = False
    teachers: list[str] = field(default_factory=list)
    xlsx_recipient: bool = False
    button_clicks: int = 0
    start_count: int = 0

    def mode_for(self, group_id: int) -> SubgroupMode:
        return self.subgroup_modes.get(group_id, SubgroupMode.ALL)
