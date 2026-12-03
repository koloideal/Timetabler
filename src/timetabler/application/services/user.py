from datetime import datetime

from timetabler.domain.schemas import User, UserStats
from timetabler.infrastructure.database.dao import UsersDAO


class UserService:
    def __init__(self, users_dao: UsersDAO) -> None:
        self.users_dao = users_dao

    async def get_or_create(self, user_id: int, username: str | None) -> tuple[User, bool]:
        user = await self.users_dao.get_by_id(user_id)
        if user is not None:
            if username is not None and user.username != username:
                user = await self.users_dao.update_username(user_id, username)
            if user is None:
                raise RuntimeError(f"update_username returned None for {user_id}")
            if user.bot_blocked:
                await self.users_dao.set_bot_blocked(user_id, False)
                user.bot_blocked = False
            return user, False

        user = await self.users_dao.create(user_id, username)
        if user is None:
            raise RuntimeError(f"create returned None for {user_id}")
        return user, True

    async def get_by_id(self, user_id: int) -> User | None:
        return await self.users_dao.get_by_id(user_id)

    async def update_username(self, user_id: int, username: str | None) -> User | None:
        return await self.users_dao.update_username(user_id, username)

    async def complete_onboarding(
        self,
        user_id: int,
        username: str | None,
        main_group: int | None,
        groups: list[str],
        role: str | None = None,
        self_teacher: str | None = None,
    ) -> User | None:
        user, _ = await self.get_or_create(user_id, username)
        wanted = set(groups)
        if main_group is not None:
            wanted.add(str(main_group))
        if wanted != set(user.groups):
            updated = await self.users_dao.update_groups(user_id, sorted(wanted))
            if updated is None:
                raise RuntimeError(f"update_groups returned None for {user_id}")
            user = updated
        if main_group is not None and user.main_group != main_group:
            updated = await self.users_dao.set_main_group(user_id, main_group)
            if updated is None:
                raise RuntimeError(f"set_main_group returned None for {user_id}")
            user = updated
        if role is not None and user.role != role:
            updated = await self.users_dao.set_role(user_id, role)
            if updated is not None:
                user = updated
        if self_teacher is not None:
            updated = await self.set_self_teacher(user_id, self_teacher)
            if updated is not None:
                user = updated
        return user

    async def get_by_username(self, username: str) -> User | None:
        return await self.users_dao.get_by_username(username)

    async def list_users(self) -> list[User]:
        return await self.users_dao.get_all()

    async def list_by_group(self, group_id: int) -> list[User]:
        return await self.users_dao.get_subscribed_to_group(str(group_id))

    async def set_group_membership(
        self, user_id: int, group_id: int, subscribed: bool
    ) -> User | None:
        user = await self.users_dao.get_by_id(user_id)
        if user is None:
            return None
        groups = set(user.groups)
        groups.discard(str(group_id))
        if subscribed:
            groups.add(str(group_id))
        return await self.users_dao.update_groups(user_id, sorted(groups))

    async def set_teacher_membership(
        self, user_id: int, teacher: str, subscribed: bool
    ) -> User | None:
        user = await self.users_dao.get_by_id(user_id)
        if user is None:
            return None
        teachers = set(user.teachers)
        teachers.discard(teacher)
        if subscribed:
            teachers.add(teacher)
        return await self.users_dao.update_teachers(
            user_id, sorted(teachers, key=str.lower)
        )

    async def set_main_group(self, user_id: int, group_id: int | None) -> User | None:
        user = await self.users_dao.get_by_id(user_id)
        if user is None:
            return None
        groups = set(user.groups)
        if user.main_group is not None and user.main_group != group_id:
            groups.discard(str(user.main_group))
        if group_id is not None:
            groups.add(str(group_id))
        if groups != set(user.groups):
            await self.users_dao.update_groups(user_id, sorted(groups))
        return await self.users_dao.set_main_group(user_id, group_id)

    async def set_notifications(self, user_id: int, enabled: bool) -> User | None:
        return await self.users_dao.set_notifications(user_id, enabled)

    async def set_subgroup_mode(
        self, user_id: int, group_id: int, mode: str
    ) -> User | None:
        if mode not in {"a", "1", "2"}:
            return None
        return await self.users_dao.set_subgroup_mode(user_id, group_id, mode)

    async def set_role(self, user_id: int, role: str | None) -> User | None:
        return await self.users_dao.set_role(user_id, role)

    async def set_self_teacher(
        self, user_id: int, teacher: str | None
    ) -> User | None:
        user = await self.users_dao.get_by_id(user_id)
        if user is None:
            return None
        if teacher is not None and teacher not in user.teachers:
            teachers = sorted({*user.teachers, teacher}, key=str.lower)
            await self.users_dao.update_teachers(user_id, teachers)
        return await self.users_dao.set_self_teacher(user_id, teacher)

    async def set_pin(self, user_id: int, enabled: bool) -> User | None:
        return await self.users_dao.set_pin_enabled(user_id, enabled)

    async def set_pinned_messages(
        self, user_id: int, message_ids: list[int]
    ) -> User | None:
        return await self.users_dao.set_pinned_messages(user_id, message_ids)

    async def touch_last_seen(self, user_id: int, now: datetime) -> None:
        await self.users_dao.touch_last_seen(user_id, now)

    async def get_stats(self, now: datetime) -> UserStats:
        return await self.users_dao.stats(now)

    async def is_banned(self, user_id: int) -> bool:
        user = await self.users_dao.get_by_id(user_id)
        return user.is_banned if user else False

    async def set_banned(self, user_id: int, is_banned: bool) -> User | None:
        return await self.users_dao.set_banned(user_id, is_banned)

    async def set_xlsx_recipient(
        self, user_id: int, enabled: bool
    ) -> User | None:
        return await self.users_dao.set_xlsx_recipient(user_id, enabled)

    async def delete_user(self, user_id: int) -> bool:
        return await self.users_dao.delete(user_id)

    async def xlsx_recipients(self) -> list[User]:
        return await self.users_dao.get_xlsx_recipients()
