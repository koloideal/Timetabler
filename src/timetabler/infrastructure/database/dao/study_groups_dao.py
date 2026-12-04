
from sqlalchemy import Select, delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.models import StudyGroupUsage
from timetabler.application.ports.repositories import StudyGroupRepository, StudyGroupUsageRepository
from timetabler.domain.groups import StudyGroup
from timetabler.infrastructure.database.dao.base import SqlAlchemyDAO
from timetabler.infrastructure.database.models import GroupChat as OrmGroupChat
from timetabler.infrastructure.database.models import StudyGroup as OrmStudyGroup
from timetabler.infrastructure.database.models import TimetableRevisionEntry as OrmEntry
from timetabler.infrastructure.database.models import User as OrmUser


class StudyGroupsDAO(SqlAlchemyDAO, StudyGroupRepository, StudyGroupUsageRepository):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, group_id: int) -> StudyGroup | None:
        query = select(OrmStudyGroup).where(OrmStudyGroup.group_id == group_id)
        result = await self.execute(query)
        orm_group = result.scalar_one_or_none()

        if orm_group:
            return self._map_to_domain(orm_group)

        return None

    async def get_all(self) -> list[StudyGroup]:
        query = select(OrmStudyGroup).order_by(OrmStudyGroup.group_id)
        result = await self.execute(query)
        return [self._map_to_domain(g) for g in result.scalars().all()]

    async def create(self, group_id: int, alias: str | None) -> StudyGroup | None:
        stmt = (
            insert(OrmStudyGroup)
            .values(group_id=group_id, alias=alias)
            .on_conflict_do_nothing(index_elements=["group_id"])
        )
        await self.execute(stmt)
        await self.flush()

        return await self.get_by_id(group_id)

    async def set_alias(self, group_id: int, alias: str | None) -> StudyGroup | None:
        stmt = (
            update(OrmStudyGroup)
            .where(OrmStudyGroup.group_id == group_id)
            .values(alias=alias)
        )
        await self.execute(stmt)
        await self.flush()

        return await self.get_by_id(group_id)

    async def remove(self, group_id: int) -> bool:
        stmt = delete(OrmStudyGroup).where(OrmStudyGroup.group_id == group_id)
        result = await self.execute(stmt)
        assert isinstance(result, CursorResult)
        return result.rowcount > 0

    async def get_usage(self, group_id: int) -> StudyGroupUsage:
        revision_entries = await self._count(
            select(func.count()).select_from(OrmEntry).where(
                OrmEntry.study_group_id == group_id
            )
        )
        user_subscriptions = await self._count(
            select(func.count()).select_from(OrmUser).where(
                OrmUser.groups.any(literal(str(group_id)))
            )
        )
        main_group_users = await self._count(
            select(func.count()).select_from(OrmUser).where(
                OrmUser.main_group == group_id
            )
        )
        group_chats = await self._count(
            select(func.count()).select_from(OrmGroupChat).where(
                OrmGroupChat.study_groups.any(literal(group_id))
            )
        )
        return StudyGroupUsage(
            revision_entries=revision_entries,
            user_subscriptions=user_subscriptions,
            main_group_users=main_group_users,
            group_chats=group_chats,
        )

    async def _count(self, query: Select[tuple[int]]) -> int:
        return int((await self.execute(query)).scalar_one())

    def _map_to_domain(self, orm_group: OrmStudyGroup) -> StudyGroup:
        return StudyGroup(
            group_id=orm_group.group_id,
            alias=orm_group.alias,
            created_at=orm_group.created_at,
        )
