from timetabler.application.ports.repositories import (
    UserLookupRepository,
    UserPreferenceRepository,
)
from timetabler.domain.users import User


class UserPreferenceService:
    def __init__(
        self,
        preferences: UserPreferenceRepository,
        lookup: UserLookupRepository,
    ) -> None:
        self.preferences = preferences
        self.lookup = lookup

    async def set_notifications(self, user_id: int, enabled: bool) -> User | None:
        return await self.preferences.set_notifications(user_id, enabled)

    async def toggle_notifications(self, user_id: int) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        return await self.preferences.set_notifications(user_id, not user.notifications_enabled)
