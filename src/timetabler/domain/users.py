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
    main_group: int | None = None
    teachers: list[str] = field(default_factory=list)
    is_schedule_admin: bool = False

    def mode_for(self, group_id: int) -> SubgroupMode:
        return self.subgroup_modes.get(group_id, SubgroupMode.ALL)

    def is_effective_schedule_admin(self, creator_id: int) -> bool:
        return self.is_schedule_admin or self.user_id == creator_id
