from timetabler.application.ports.repositories import UserActivityRepository


class TrackUserActivity:
    def __init__(self, activity: UserActivityRepository) -> None:
        self.activity = activity

    async def execute(
        self, user_id: int, *, button_clicks: int = 0, start_count: int = 0
    ) -> None:
        await self.activity.bump_activity(
            user_id, button_clicks=button_clicks, start_count=start_count
        )
