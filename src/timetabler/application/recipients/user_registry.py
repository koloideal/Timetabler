import logging

from timetabler.application.ports.notifier import CreatorNotifier
from timetabler.application.ports.repositories import (
    UserDeliveryStateRepository,
    UserIdentityRepository,
    UserLookupRepository,
    UserModerationRepository,
    UserSubscriptionRepository,
)
from timetabler.application.recipients.user_subscriptions import UserSubscriptionService
from timetabler.domain.users import User, UserRole


class UserRegistry:
    def __init__(
        self,
        lookup: UserLookupRepository,
        identity: UserIdentityRepository,
        subscriptions: UserSubscriptionRepository,
        subscription_service: UserSubscriptionService,
        moderation: UserModerationRepository,
        delivery_states: UserDeliveryStateRepository,
        notifier: CreatorNotifier,
    ) -> None:
        self.lookup = lookup
        self.identity = identity
        self.subscriptions = subscriptions
        self.subscription_service = subscription_service
        self.moderation = moderation
        self.delivery_states = delivery_states
        self.notifier = notifier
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
            updated = await self.subscription_service.set_self_teacher(user_id, self_teacher)
            if updated is not None:
                user = updated
        await self.notifier.notify_new_user(user)
        return user
