from timetabler.application.scheduling.publishing.direct_message_delivery import DirectMessageDeliveryService
from timetabler.application.ports.repositories import (
    UserLookupRepository,
    UserSubscriptionRepository,
)
from timetabler.domain.users import SubgroupMode, User


class UserSubscriptionService:
    def __init__(
        self,
        lookup: UserLookupRepository,
        subscriptions: UserSubscriptionRepository,
        direct_delivery: "DirectMessageDeliveryService",
    ) -> None:
        self.lookup = lookup
        self.subscriptions = subscriptions
        self.direct_delivery = direct_delivery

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
        if (
            user.main_group is not None
            and user.main_group != group_id
        ):
            await self.direct_delivery.drop_group_messages(user_id, user.main_group)
        groups = set(user.groups)
        if user.main_group is not None and user.main_group != group_id:
            groups.discard(user.main_group)
        if group_id is not None:
            groups.add(group_id)
        if groups != set(user.groups):
            await self.subscriptions.update_groups(user_id, sorted(groups))
        return await self.subscriptions.set_main_group(user_id, group_id)

    async def set_subgroup_mode(
        self, user_id: int, group_id: int, mode: SubgroupMode
    ) -> User | None:
        return await self.subscriptions.set_subgroup_mode(user_id, group_id, mode)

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
