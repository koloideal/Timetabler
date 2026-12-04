import re
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class StudyGroup:
    group_id: int
    alias: str | None
    created_at: datetime


def course_of(group: StudyGroup) -> int | None:
    if group.alias and (m := re.search(r"(\d+)\s*курс", group.alias, re.IGNORECASE)):
        return int(m.group(1))
    last = group.group_id % 10
    return 7 - last if 3 <= last <= 6 else None


def specialty_code(group: StudyGroup) -> str:
    return str(group.group_id)[0]
