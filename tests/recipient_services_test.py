from timetabler.application.models.recipients import ChatInspection
import asyncio
from datetime import UTC, datetime

import pytest

from timetabler.application.recipients.manageable_chats import ManageableChatsService
from timetabler.application.recipients.prune_dead_chats import PruneDeadChats
from timetabler.application.recipients.study_group import GroupAliasTooLongError, StudyGroupService
from timetabler.domain.recipients import GroupChat, GroupChatStatus


class _Usage:
    async def get_usage(self, group_id):
        raise AssertionError("usage is not needed in alias tests")


class _StudyGroupsDAO:
    def __init__(self) -> None:
        self.alias = None
        self.calls = []

    async def set_alias(self, group_id, alias):
        self.calls.append((group_id, alias))
        self.alias = alias
        return alias


def test_study_group_alias_is_normalized_before_persistence() -> None:
    async def run():
        dao = _StudyGroupsDAO()
        service = StudyGroupService(dao, _Usage(), 5)
        await service.set_alias(2124, "  abc  ")
        await service.set_alias(2124, "   ")
        return dao.calls

    assert asyncio.run(run()) == [(2124, "abc"), (2124, None)]


def test_study_group_alias_length_is_application_invariant() -> None:
    async def run():
        dao = _StudyGroupsDAO()
        service = StudyGroupService(dao, _Usage(), 3)
        with pytest.raises(GroupAliasTooLongError):
            await service.set_alias(2124, "abcd")
        return dao.calls

    assert asyncio.run(run()) == []


class _Membership:
    def __init__(self) -> None:
        self.admins = set()
        self.members = set()

    async def is_admin(self, chat_id, user_id):
        return (chat_id, user_id) in self.admins

    async def bot_is_member(self, chat_id):
        return chat_id in self.members


class _GroupChats:
    def __init__(self, chats) -> None:
        self.chats = chats

    async def list_chats(self):
        return self.chats


def _chat(chat_id: int) -> GroupChat:
    return GroupChat(
        chat_id=chat_id,
        title=str(chat_id),
        status=GroupChatStatus.ACTIVE,
        study_groups=[2124],
        pin_enabled=False,
        pinned_message_ids=[],
        added_by_user_id=None,
        configured_by_user_id=None,
        created_at=datetime.now(UTC),
    )


def test_manageable_chats_filters_through_membership_port_and_caches() -> None:
    async def run():
        membership = _Membership()
        membership.members.update({1, 2, 3})
        membership.admins.update({(1, 42), (3, 42)})
        service = ManageableChatsService(membership)
        chats = [_chat(1), _chat(2), _chat(3), _chat(4)]
        first = await service.manageable_chats(_GroupChats(chats), 42)
        second = await service.manageable_chats(_GroupChats([]), 42)
        return [chat.chat_id for chat in first], [chat.chat_id for chat in second]

    assert asyncio.run(run()) == ([1, 3], [1, 3])


class _ConfigurableGroupChatsDAO:
    def __init__(self, chat: GroupChat) -> None:
        self.chat = chat
        self.status = None

    async def get_by_id(self, chat_id):
        return self.chat if chat_id == self.chat.chat_id else None

    async def set_status(self, chat_id, status):
        self.status = status
        return self.chat


def test_group_chat_cannot_be_enabled_without_study_groups() -> None:
    async def run() -> None:
        from timetabler.application.recipients.group_chat import (
            GroupChatNotConfigurableError,
            GroupChatService,
        )

        chat = _chat(1)
        chat.study_groups = []
        service = GroupChatService(
            _ConfigurableGroupChatsDAO(chat),
            _ConfigurableGroupChatsDAO(chat),
            _ConfigurableGroupChatsDAO(chat),
        )
        with pytest.raises(GroupChatNotConfigurableError):
            await service.set_enabled(1, True)

    asyncio.run(run())


class _Inspector:
    def __init__(self, inspections: dict[int, ChatInspection]) -> None:
        self.inspections = inspections

    async def inspect(self, chat_id):
        return self.inspections.get(chat_id)


class _PruneGroupChats:
    def __init__(self, chats: list[GroupChat]) -> None:
        self.chats = chats
        self.removed = []

    async def list_chats(self):
        return self.chats

    async def remove(self, chat_id):
        self.removed.append(chat_id)
        return True


def test_prune_dead_chats_removes_unreachable_and_linked_discussions() -> None:
    async def run():
        from timetabler.application.models import ChatInspection

        chats = [_chat(1), _chat(2), _chat(3)]
        service = _PruneGroupChats(chats)
        inspector = _Inspector({2: ChatInspection(None), 3: ChatInspection(-100)})
        pruned = await PruneDeadChats(service, inspector).execute()
        return pruned, service.removed

    assert asyncio.run(run()) == (2, [1, 3])


def test_study_group_delete_is_rejected_when_group_is_used() -> None:
    from timetabler.application.models import StudyGroupUsage
    from timetabler.application.recipients.study_group import StudyGroupInUseError

    class Usage:
        async def get_usage(self, group_id):
            return StudyGroupUsage(
                revision_entries=1,
                user_subscriptions=0,
                main_group_users=0,
                group_chats=0,
            )

    class Groups:
        async def remove(self, group_id):
            raise AssertionError("must not remove a used group")

    async def run() -> None:
        service = StudyGroupService(Groups(), Usage(), 5)
        with pytest.raises(StudyGroupInUseError):
            await service.delete_group(2124)

    asyncio.run(run())
