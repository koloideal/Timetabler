import logging

from timetabler.application.config import CreatorConfig
from timetabler.application.ports.repositories import (
    UserIdentityRepository,
    UserLookupRepository,
    UserModerationRepository,
)
from timetabler.domain.users import User, UserRole


class UserModerationService:
    def __init__(
        self,
        moderation: UserModerationRepository,
        identity: UserIdentityRepository,
        lookup: UserLookupRepository,
        creator_config: CreatorConfig,
    ) -> None:
        self.moderation = moderation
        self.identity = identity
        self.lookup = lookup
        self.creator_id = creator_config.creator_id
        self._events = logging.getLogger("events")

    async def set_role(self, user_id: int, role: UserRole | None) -> User | None:
        return await self.moderation.set_role(user_id, role)

    async def set_schedule_admin(self, user_id: int, enabled: bool) -> User | None:
        if user_id == self.creator_id and not enabled:
            return await self.lookup.get_by_id(user_id)
        user = await self.moderation.set_schedule_admin(user_id, enabled)
        if user is not None:
            state = "назначен админом расписания" if enabled else "снят с админов расписания"
            self._events.info("🛡 Пользователь %s %s", user_id, state)
        return user

    async def toggle_schedule_admin(self, user_id: int) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        return await self.set_schedule_admin(
            user_id, not user.is_effective_schedule_admin(self.creator_id)
        )

    async def set_banned(self, user_id: int, is_banned: bool) -> User | None:
        user = await self.moderation.set_banned(user_id, is_banned)
        if user is not None:
            marker = "🔴" if is_banned else "🟢"
            state = "заблокирован" if is_banned else "разблокирован"
            self._events.info("%s Пользователь %s %s", marker, user_id, state)
        return user

    async def toggle_banned(self, user_id: int) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        return await self.set_banned(user_id, not user.is_banned)

    async def delete_user(self, user_id: int) -> bool:
        deleted = await self.identity.delete(user_id)
        if deleted:
            self._events.info("🗑 Пользователь %s удалён", user_id)
        return deleted
