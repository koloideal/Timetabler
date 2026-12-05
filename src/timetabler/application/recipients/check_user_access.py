from datetime import datetime

from timetabler.application.ports.repositories import (
    UserActivityRepository,
    UserDeliveryStateRepository,
    UserLookupRepository,
)


class CheckUserAccess:
    def __init__(
        self,
        users: UserLookupRepository,
        delivery_states: UserDeliveryStateRepository,
        activity: UserActivityRepository,
    ) -> None:
        self.users = users
        self.delivery_states = delivery_states
        self.activity = activity

    async def execute(self, user_id: int, now: datetime) -> bool:
        user = await self.users.get_by_id(user_id)
        state = await self.delivery_states.get_state(user_id)
        if state is not None and state.bot_blocked:
            await self.delivery_states.set_bot_blocked(user_id, False)
        await self.activity.touch_last_seen(user_id, now)
        return user.is_banned if user else False
