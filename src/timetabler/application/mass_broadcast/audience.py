import re
from dataclasses import dataclass, field
from enum import StrEnum

from timetabler.application.ports.repositories import (
    GroupChatLookupRepository,
    StudyGroupRepository,
    UserRosterRepository,
)
from timetabler.domain.groups import StudyGroup, course_of, specialty_code


class AudienceMode(StrEnum):
    ALL = "all"
    COURSES = "courses"
    SPECIALTIES = "specialties"
    GROUPS = "groups"
    MIN_GROUPS = "min_groups"


def _specialty_labels(groups: list[StudyGroup]) -> dict[str, str]:
    labels: dict[str, str] = {}
    for group in sorted(groups, key=lambda g: g.group_id):
        code = specialty_code(group)
        if code in labels or not group.alias:
            continue
        label = re.sub(
            r"\s+после\s+\d+\b", "",
            re.sub(r",?\s*\d+\s*курс.*$", "", group.alias, flags=re.IGNORECASE),
            flags=re.IGNORECASE,
        ).strip()
        if label:
            labels[code] = label
    return {code: labels.get(code, f"Спец. {code}") for code in {specialty_code(g) for g in groups}}


@dataclass
class AudienceSpec:
    mode: AudienceMode = AudienceMode.ALL
    values: list[str] = field(default_factory=list)
    include_chats: bool = True


@dataclass
class Audience:
    user_ids: list[int] = field(default_factory=list)
    chat_ids: list[int] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.user_ids) + len(self.chat_ids)


def _target_groups(spec: AudienceSpec, groups: list[StudyGroup]) -> set[int] | None:
    if spec.mode == AudienceMode.ALL:
        return None
    wanted = set(spec.values)
    if spec.mode == AudienceMode.COURSES:
        return {g.group_id for g in groups if str(course_of(g)) in wanted}
    if spec.mode == AudienceMode.SPECIALTIES:
        return {g.group_id for g in groups if specialty_code(g) in wanted}
    return {g.group_id for g in groups if str(g.group_id) in wanted}


class AudienceService:
    def __init__(
        self,
        users_dao: UserRosterRepository,
        group_chats_dao: GroupChatLookupRepository,
        study_groups_dao: StudyGroupRepository,
    ) -> None:
        self.users_dao = users_dao
        self.group_chats_dao = group_chats_dao
        self.study_groups_dao = study_groups_dao

    async def options(self, raw_mode: str | AudienceMode) -> list[tuple[str, str]]:
        mode = AudienceMode(raw_mode)
        groups = await self.study_groups_dao.get_all()
        if mode == AudienceMode.COURSES:
            courses = sorted({c for g in groups if (c := course_of(g)) is not None})
            return [(f"{c} курс", str(c)) for c in courses]
        if mode == AudienceMode.SPECIALTIES:
            labels = _specialty_labels(groups)
            return [(labels[c], c) for c in sorted(labels)]
        return [(str(g.group_id), str(g.group_id)) for g in sorted(groups, key=lambda g: g.group_id)]

    async def resolve(self, spec: AudienceSpec) -> Audience:
        users = [u for u in await self.users_dao.get_all() if not u.is_banned]
        audience = Audience()
        if spec.mode == AudienceMode.MIN_GROUPS:
            n = int(spec.values[0]) if spec.values else 0
            audience.user_ids = [
                u.user_id for u in users if len(u.groups) + (u.main_group is not None) > n
            ]
            if spec.include_chats:
                audience.chat_ids = [
                    c.chat_id for c in await self.group_chats_dao.get_active()
                    if len(c.study_groups) > n
                ]
            return audience
        targets = _target_groups(spec, await self.study_groups_dao.get_all())
        if targets is None:
            audience.user_ids = [u.user_id for u in users]
        else:
            audience.user_ids = [u.user_id for u in users if targets & set(u.groups)]
        if spec.include_chats:
            chats = await self.group_chats_dao.get_active()
            audience.chat_ids = [
                c.chat_id
                for c in chats
                if targets is None or targets & set(c.study_groups)
            ]
        return audience
