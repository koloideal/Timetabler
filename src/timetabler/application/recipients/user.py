import logging

from timetabler.application.ports.repositories import (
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


class UserService:
    def __init__(
        self,
        lookup: UserLookupRepository,
        roster: UserRosterRepository,
        delivery_audience: UserDeliveryAudienceRepository,
        identity: UserIdentityRepository,
        subscriptions: UserSubscriptionRepository,
        preferences: UserPreferenceRepository,
        moderation: UserModerationRepository,
        delivery_states: UserDeliveryStateRepository,
    ) -> None:
        self.lookup = lookup
        self.roster = roster
        self.delivery_audience = delivery_audience
        self.identity = identity
        self.subscriptions = subscriptions
        self.preferences = preferences
        self.moderation = moderation
        self.delivery_states = delivery_states
        self._events = logging.getLogger("events")

    async def get_or_create(self, user_id: int, username: str | None) -> tuple[User, bool]:
        user = await self.lookup.get_by_id(user_id)
        if user is not None:
            if username is not None and user.username != username:
                user = await self.identity.update_username(user_id, username)
            if user is None:
                raise RuntimeError(f"update_username returned None for {user_id}")
            state = await self.delivery_states.get_state(user_id)
            if state is not None and state.bot_blocked:
                await self.delivery_states.set_bot_blocked(user_id, False)
            return user, False

        user = await self.identity.create(user_id, username)
        if user is None:
            raise RuntimeError(f"create returned None for {user_id}")
        self._events.info("👤 Новый пользователь %s (@%s)", user_id, username or "—")
        return user, True

    async def get_by_id(self, user_id: int) -> User | None:
        return await self.lookup.get_by_id(user_id)

    async def sync_username(self, user_id: int, username: str | None) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None or username is None or user.username == username:
            return user
        return await self.identity.update_username(user_id, username)

    async def complete_onboarding(
        self,
        user_id: int,
        username: str | None,
        main_group: int | None,
        groups: list[int],
        role: UserRole | None = None,
        self_teacher: str | None = None,
    ) -> User | None:
        user, _ = await self.get_or_create(user_id, username)
        wanted = set(groups)
        if main_group is not None:
            wanted.add(main_group)
        if wanted != set(user.groups):
            updated = await self.subscriptions.update_groups(user_id, sorted(wanted))
            if updated is None:
                raise RuntimeError(f"update_groups returned None for {user_id}")
            user = updated
        if main_group is not None and user.main_group != main_group:
            updated = await self.subscriptions.set_main_group(user_id, main_group)
            if updated is None:
                raise RuntimeError(f"set_main_group returned None for {user_id}")
            user = updated
        if role is not None and user.role != role:
            updated = await self.moderation.set_role(user_id, role)
            if updated is not None:
                user = updated
        if self_teacher is not None:
            updated = await self.set_self_teacher(user_id, self_teacher)
            if updated is not None:
                user = updated
        return user

    async def list_users(self) -> list[User]:
        return await self.roster.get_all()

    async def list_by_group(self, group_id: int) -> list[User]:
        return await self.roster.get_subscribed_to_group(group_id)

    async def set_group_membership(
        self, user_id: int, group_id: int, subscribed: bool
    ) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        groups = set(user.groups)
        groups.discard(group_id)
        if subscribed:
            groups.add(group_id)
        return await self.subscriptions.update_groups(user_id, sorted(groups))

    async def set_teacher_membership(
        self, user_id: int, teacher: str, subscribed: bool
    ) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        teachers = set(user.teachers)
        teachers.discard(teacher)
        if subscribed:
            teachers.add(teacher)
        return await self.subscriptions.update_teachers(
            user_id, sorted(teachers, key=str.lower)
        )

    async def set_main_group(self, user_id: int, group_id: int | None) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        groups = set(user.groups)
        if user.main_group is not None and user.main_group != group_id:
            groups.discard(user.main_group)
        if group_id is not None:
            groups.add(group_id)
        if groups != set(user.groups):
            await self.subscriptions.update_groups(user_id, sorted(groups))
        return await self.subscriptions.set_main_group(user_id, group_id)

    async def set_notifications(self, user_id: int, enabled: bool) -> User | None:
        return await self.preferences.set_notifications(user_id, enabled)

    async def set_subgroup_mode(
        self, user_id: int, group_id: int, mode: SubgroupMode
    ) -> User | None:
        return await self.subscriptions.set_subgroup_mode(user_id, group_id, mode)

    async def set_role(self, user_id: int, role: UserRole | None) -> User | None:
        return await self.moderation.set_role(user_id, role)

    async def set_self_teacher(
        self, user_id: int, teacher: str | None
    ) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        if teacher is not None and teacher not in user.teachers:
            teachers = sorted({*user.teachers, teacher}, key=str.lower)
            await self.subscriptions.update_teachers(user_id, teachers)
        return await self.subscriptions.set_self_teacher(user_id, teacher)

    async def set_banned(self, user_id: int, is_banned: bool) -> User | None:
        user = await self.moderation.set_banned(user_id, is_banned)
        if user is not None:
            marker = "🔴" if is_banned else "🟢"
            state = "заблокирован" if is_banned else "разблокирован"
            self._events.info("%s Пользователь %s %s", marker, user_id, state)
        return user

    async def set_xlsx_recipient(
        self, user_id: int, enabled: bool
    ) -> User | None:
        return await self.preferences.set_xlsx_recipient(user_id, enabled)

    async def delete_user(self, user_id: int) -> bool:
        deleted = await self.identity.delete(user_id)
        if deleted:
            self._events.info("🗑 Пользователь %s удалён", user_id)
        return deleted

    async def xlsx_recipients(self) -> list[User]:
        return await self.delivery_audience.get_xlsx_recipients()
