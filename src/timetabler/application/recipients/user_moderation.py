import logging

from timetabler.application.ports.repositories import (
    UserIdentityRepository,
    UserModerationRepository,
)
from timetabler.domain.users import User, UserRole


class UserModerationService:
    def __init__(
        self,
        moderation: UserModerationRepository,
        identity: UserIdentityRepository,
    ) -> None:
        self.moderation = moderation
        self.identity = identity
        self._events = logging.getLogger("events")

    async def set_role(self, user_id: int, role: UserRole | None) -> User | None:
        return await self.moderation.set_role(user_id, role)

    async def set_banned(self, user_id: int, is_banned: bool) -> User | None:
        user = await self.moderation.set_banned(user_id, is_banned)
        if user is not None:
            marker = "🔴" if is_banned else "🟢"
            state = "заблокирован" if is_banned else "разблокирован"
            self._events.info("%s Пользователь %s %s", marker, user_id, state)
        return user

    async def delete_user(self, user_id: int) -> bool:
        deleted = await self.identity.delete(user_id)
        if deleted:
            self._events.info("🗑 Пользователь %s удалён", user_id)
        return deleted
