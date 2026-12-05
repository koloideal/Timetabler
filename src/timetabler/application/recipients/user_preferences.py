from timetabler.application.ports.repositories import (
    UserDeliveryAudienceRepository,
    UserPreferenceRepository,
)
from timetabler.domain.users import User


class UserPreferenceService:
    def __init__(
        self,
        preferences: UserPreferenceRepository,
        delivery_audience: UserDeliveryAudienceRepository,
    ) -> None:
        self.preferences = preferences
        self.delivery_audience = delivery_audience

    async def set_notifications(self, user_id: int, enabled: bool) -> User | None:
        return await self.preferences.set_notifications(user_id, enabled)

    async def set_xlsx_recipient(
        self, user_id: int, enabled: bool
    ) -> User | None:
        return await self.preferences.set_xlsx_recipient(user_id, enabled)

    async def xlsx_recipients(self) -> list[User]:
        return await self.delivery_audience.get_xlsx_recipients()
