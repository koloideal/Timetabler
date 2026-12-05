from timetabler.application.ports.repositories import (
    UserDeliveryAudienceRepository,
    UserLookupRepository,
    UserPreferenceRepository,
)
from timetabler.domain.users import User


class UserPreferenceService:
    def __init__(
        self,
        preferences: UserPreferenceRepository,
        delivery_audience: UserDeliveryAudienceRepository,
        lookup: UserLookupRepository,
    ) -> None:
        self.preferences = preferences
        self.delivery_audience = delivery_audience
        self.lookup = lookup

    async def set_notifications(self, user_id: int, enabled: bool) -> User | None:
        return await self.preferences.set_notifications(user_id, enabled)

    async def set_xlsx_recipient(
        self, user_id: int, enabled: bool
    ) -> User | None:
        return await self.preferences.set_xlsx_recipient(user_id, enabled)

    async def toggle_notifications(self, user_id: int) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        return await self.preferences.set_notifications(user_id, not user.notifications_enabled)

    async def toggle_xlsx_recipient(self, user_id: int) -> User | None:
        user = await self.lookup.get_by_id(user_id)
        if user is None:
            return None
        return await self.preferences.set_xlsx_recipient(user_id, not user.xlsx_recipient)

    async def xlsx_recipients(self) -> list[User]:
        return await self.delivery_audience.get_xlsx_recipients()
