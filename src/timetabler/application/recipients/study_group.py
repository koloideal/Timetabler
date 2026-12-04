from timetabler.application.models import StudyGroupUsage
from timetabler.application.ports.repositories import StudyGroupRepository, StudyGroupUsageRepository
from timetabler.domain.groups import StudyGroup


class GroupAliasTooLongError(ValueError):
    def __init__(self, max_length: int) -> None:
        super().__init__(f"alias is longer than {max_length} characters")
        self.max_length = max_length


class StudyGroupInUseError(ValueError):
    def __init__(self, usage: StudyGroupUsage) -> None:
        super().__init__("study group is still in use")
        self.usage = usage


class StudyGroupService:
    def __init__(
        self,
        study_groups_dao: StudyGroupRepository,
        usage: StudyGroupUsageRepository,
        max_alias_length: int,
    ) -> None:
        self.study_groups_dao = study_groups_dao
        self.usage = usage
        self.max_alias_length = max_alias_length

    async def list_groups(self) -> list[StudyGroup]:
        return await self.study_groups_dao.get_all()

    async def get_by_id(self, group_id: int) -> StudyGroup | None:
        return await self.study_groups_dao.get_by_id(group_id)

    async def set_alias(self, group_id: int, alias: str | None) -> StudyGroup | None:
        normalized = alias.strip() if alias is not None else None
        if normalized and len(normalized) > self.max_alias_length:
            raise GroupAliasTooLongError(self.max_alias_length)
        return await self.study_groups_dao.set_alias(group_id, normalized or None)

    async def delete_group(self, group_id: int) -> bool:
        usage = await self.usage.get_usage(group_id)
        if usage.used:
            raise StudyGroupInUseError(usage)
        return await self.study_groups_dao.remove(group_id)
