from datetime import datetime, timedelta

from sqlalchemy import delete, desc, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.models import (
    UserAccount,
    UserActivity,
    UserDeliveryState,
    UserStats,
)
from timetabler.application.ports.repositories import (
    UserAccountRepository,
    UserActivityRepository,
    UserDeliveryAudienceRepository,
    UserDeliveryStateRepository,
    UserIdentityRepository,
    UserLookupRepository,
    UserModerationRepository,
    UserPreferenceRepository,
    UserRosterRepository,
    UserSubscriptionRepository,
)
from timetabler.domain.users import SubgroupMode, User, UserRole
from timetabler.infrastructure.database.dao.base import SqlAlchemyDAO
from timetabler.infrastructure.database.models import User as OrmUser


class UsersDAO(
    SqlAlchemyDAO,
    UserLookupRepository,
    UserRosterRepository,
    UserDeliveryAudienceRepository,
    UserIdentityRepository,
    UserSubscriptionRepository,
    UserPreferenceRepository,
    UserModerationRepository,
    UserDeliveryStateRepository,
    UserActivityRepository,
    UserAccountRepository,
):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, user_id: int) -> User | None:
        query = select(OrmUser).where(OrmUser.user_id == user_id)
        result = await self.execute(query)
        orm_user = result.scalar_one_or_none()

        if orm_user:
            return self._map_to_domain(orm_user)

        return None

    async def create(self, user_id: int, username: str | None) -> User | None:
        new_orm_user = (
            insert(OrmUser)
            .values(user_id=user_id, username=username)
            .on_conflict_do_nothing(index_elements=["user_id"])
        )

        await self.execute(new_orm_user)
        await self.flush()

        orm_user = await self.scalar(select(OrmUser).where(OrmUser.user_id == user_id))
        if not orm_user:
            return None

        return self._map_to_domain(orm_user)

    async def get_by_username(self, username: str) -> User | None:
        query = select(OrmUser).where(OrmUser.username == username)
        result = await self.execute(query)
        orm_user = result.scalar_one_or_none()

        if orm_user:
            return self._map_to_domain(orm_user)

        return None

    async def get_all(self) -> list[User]:
        query = select(OrmUser)
        result = await self.execute(query)
        return [self._map_to_domain(u) for u in result.scalars().all()]

    async def get_delivery_candidates(self) -> list[User]:
        query = select(OrmUser).where(
            OrmUser.is_banned.is_(False),
            OrmUser.bot_blocked.is_(False),
        )
        result = await self.execute(query)
        return [self._map_to_domain(u) for u in result.scalars().all()]

    async def get_subscribed_to_group(self, group_id: int) -> list[User]:
        query = select(OrmUser).where(OrmUser.groups.any(literal(str(group_id))))
        result = await self.execute(query)
        return [self._map_to_domain(u) for u in result.scalars().all()]

    async def update_groups(self, user_id: int, groups: list[int]) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(groups=[str(g) for g in groups])
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()

        if not orm_user:
            return None

        return self._map_to_domain(orm_user)

    async def update_teachers(self, user_id: int, teachers: list[str]) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(teachers=teachers)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()

        if not orm_user:
            return None

        return self._map_to_domain(orm_user)

    async def update_username(self, user_id: int, username: str | None) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(username=username)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()

        if not orm_user:
            return None

        return self._map_to_domain(orm_user)

    async def set_notifications(self, user_id: int, enabled: bool) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(notifications_enabled=enabled)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()

        if not orm_user:
            return None

        return self._map_to_domain(orm_user)

    async def set_subgroup_mode(
        self, user_id: int, group_id: int, mode: SubgroupMode
    ) -> User | None:
        user = await self.get_by_id(user_id)
        if user is None:
            return None
        modes = {str(g): mode.value for g, mode in user.subgroup_modes.items()}
        key = str(group_id)
        if mode == SubgroupMode.ALL:
            modes.pop(key, None)
        else:
            modes[key] = mode.value
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(subgroup_modes=modes)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()

        if not orm_user:
            return None

        return self._map_to_domain(orm_user)

    async def set_role(self, user_id: int, role: UserRole | None) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(role=role.value if role else None)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()
        if not orm_user:
            return None
        return self._map_to_domain(orm_user)

    async def set_self_teacher(
        self, user_id: int, teacher: str | None
    ) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(self_teacher=teacher)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()
        if not orm_user:
            return None
        return self._map_to_domain(orm_user)

    async def set_main_group(self, user_id: int, group_id: int | None) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(main_group=group_id)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()
        if not orm_user:
            return None
        return self._map_to_domain(orm_user)

    async def set_banned(self, user_id: int, is_banned: bool) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(is_banned=is_banned)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()

        if not orm_user:
            return None

        return self._map_to_domain(orm_user)

    async def set_xlsx_recipient(
        self, user_id: int, enabled: bool
    ) -> User | None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(xlsx_recipient=enabled)
            .returning(OrmUser)
        )
        result = await self.execute(stmt)
        orm_user = result.scalar_one_or_none()

        if not orm_user:
            return None

        return self._map_to_domain(orm_user)

    async def get_xlsx_recipients(self) -> list[User]:
        query = select(OrmUser).where(
            OrmUser.xlsx_recipient.is_(True),
            OrmUser.is_banned.is_(False),
            OrmUser.bot_blocked.is_(False),
        )
        result = await self.execute(query)
        return [self._map_to_domain(u) for u in result.scalars().all()]

    async def get_state(self, user_id: int) -> UserDeliveryState | None:
        query = select(OrmUser.bot_blocked).where(OrmUser.user_id == user_id)
        blocked = await self.scalar(query)
        if blocked is None:
            return None
        return UserDeliveryState(user_id=user_id, bot_blocked=blocked)

    async def set_bot_blocked(self, user_id: int, blocked: bool) -> None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(bot_blocked=blocked)
        )
        await self.execute(stmt)
        await self.flush()

    async def touch_last_seen(self, user_id: int, now: datetime) -> None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(last_seen_at=now)
        )
        await self.execute(stmt)
        await self.flush()

    async def bump_activity(
        self, user_id: int, button_clicks: int = 0, start_count: int = 0
    ) -> None:
        stmt = (
            update(OrmUser)
            .where(OrmUser.user_id == user_id)
            .values(
                button_clicks=OrmUser.button_clicks + button_clicks,
                start_count=OrmUser.start_count + start_count,
            )
        )
        await self.execute(stmt)
        await self.flush()

    async def stats(self, now: datetime, top_limit: int = 5) -> UserStats:
        day = now - timedelta(hours=24)
        week = now - timedelta(days=7)
        query = select(
            func.count().label("total"),
            func.count().filter(OrmUser.is_banned).label("banned"),
            func.count().filter(~OrmUser.notifications_enabled).label("notifications_off"),
            func.count().filter(OrmUser.created_at >= day).label("new_24h"),
            func.count().filter(OrmUser.created_at >= week).label("new_7d"),
            func.count().filter(OrmUser.last_seen_at >= day).label("active_24h"),
            func.count().filter(OrmUser.last_seen_at >= week).label("active_7d"),
        )
        row = (await self.execute(query)).one()

        grp = func.unnest(OrmUser.groups).label("grp")
        top_query = (
            select(grp, func.count().label("cnt"))
            .group_by(grp)
            .order_by(desc("cnt"), grp)
            .limit(top_limit)
        )
        top_rows = (await self.execute(top_query)).all()

        tch = func.unnest(OrmUser.teachers).label("tch")
        top_teachers_query = (
            select(tch, func.count().label("cnt"))
            .group_by(tch)
            .order_by(desc("cnt"), tch)
            .limit(top_limit)
        )
        top_teacher_rows = (await self.execute(top_teachers_query)).all()

        activity = (OrmUser.button_clicks + OrmUser.start_count).label("act")
        top_active_query = (
            select(
                OrmUser.user_id, OrmUser.username,
                OrmUser.button_clicks, OrmUser.start_count, activity,
            )
            .where(OrmUser.button_clicks + OrmUser.start_count > 0)
            .order_by(desc("act"), OrmUser.user_id)
            .limit(top_limit)
        )
        top_active_rows = (await self.execute(top_active_query)).all()

        return UserStats(
            total=row.total,
            banned=row.banned,
            notifications_off=row.notifications_off,
            new_24h=row.new_24h,
            new_7d=row.new_7d,
            active_24h=row.active_24h,
            active_7d=row.active_7d,
            top_groups=[(r.grp, r.cnt) for r in top_rows],
            top_teachers=[(r.tch, r.cnt) for r in top_teacher_rows],
            top_active=[
                (
                    f"@{r.username}" if r.username else f"id {r.user_id}",
                    r.button_clicks, r.start_count,
                )
                for r in top_active_rows
            ],
        )

    async def get_account(self, user_id: int) -> UserAccount | None:
        query = select(OrmUser).where(OrmUser.user_id == user_id)
        result = await self.execute(query)
        orm_user = result.scalar_one_or_none()
        if not orm_user:
            return None
        return self._map_to_account(orm_user)

    async def list_accounts(self) -> list[UserAccount]:
        query = select(OrmUser)
        result = await self.execute(query)
        return [self._map_to_account(u) for u in result.scalars().all()]

    async def delete(self, user_id: int) -> bool:
        stmt = delete(OrmUser).where(OrmUser.user_id == user_id)
        result = await self.execute(stmt)
        await self.flush()
        return bool(self.cursor_rowcount(result))

    def _map_to_domain(self, orm_user: OrmUser) -> User:
        return User(
            user_id=orm_user.user_id,
            username=orm_user.username,
            is_banned=orm_user.is_banned,
            notifications_enabled=orm_user.notifications_enabled,
            groups=[int(g) for g in orm_user.groups if str(g).isdigit()],
            created_at=orm_user.created_at,
            subgroup_modes={
                int(g): SubgroupMode(mode)
                for g, mode in (orm_user.subgroup_modes or {}).items()
                if str(g).isdigit()
            },
            role=UserRole(orm_user.role) if orm_user.role else None,
            self_teacher=orm_user.self_teacher,
            main_group=orm_user.main_group,
            teachers=list(orm_user.teachers),
            xlsx_recipient=orm_user.xlsx_recipient,
        )

    def _map_to_account(self, orm_user: OrmUser) -> UserAccount:
        return UserAccount(
            user=self._map_to_domain(orm_user),
            delivery=UserDeliveryState(
                user_id=orm_user.user_id,
                bot_blocked=orm_user.bot_blocked,
            ),
            activity=UserActivity(
                user_id=orm_user.user_id,
                last_seen_at=orm_user.last_seen_at,
                button_clicks=orm_user.button_clicks,
                start_count=orm_user.start_count,
            ),
        )
