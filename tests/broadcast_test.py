import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

from timetabler.application.config import CreatorConfig, RevisionsConfig
from timetabler.application.models import Delivery, DeliveryKind, DeliveryStatus, SentMessage, UserDeliveryState
from timetabler.application.ports import ChatDelivery
from timetabler.application.ports.repositories import RevisionReadRepository, StudyGroupRepository
from timetabler.domain.timing import LessonTimingResolver
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.publishing.channel_delivery import ChannelDeliveryService
from timetabler.application.scheduling.publishing.direct_message_delivery import DirectMessageDeliveryService
from timetabler.application.scheduling.publishing.finalize_publication import FinalizePublication
from timetabler.application.scheduling.publishing.group_chat_delivery import GroupChatDeliveryService
from timetabler.application.scheduling.publishing.prepare_publication import PreparePublication
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.publishing.revision_delivery import RevisionDeliveryExecutor
from timetabler.application.scheduling.publishing.teacher_changes import TeacherChangeDetector
from timetabler.application.scheduling.publishing.withdraw_day import WithdrawDay
from timetabler.application.scheduling.publishing.xlsx_distribution import XlsxDistributionService
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.recipients import GroupChat
from timetabler.domain.revisions import Revision
from timetabler.domain.schedule import LessonHalf, LessonKind, ResolvedLesson
from timetabler.domain.users import SubgroupMode, User
from timetabler.presentation.messages.notifications import (
    channel_send_failed_text,
    chat_recipient_notice_text,
    revision_xlsx_caption,
)

FOR_DATE = date(2026, 11, 5)


def _lesson(group_id: int=2124, subject: str="Математика") -> ResolvedLesson:
    return ResolvedLesson(
        group_id=group_id,
        date=FOR_DATE,
        position=1,
        subgroup=None,
        ordinal=1,
        slot=1,
        half=LessonHalf.FULL,
        start=32400,
        end=38100,
        kind=LessonKind.LESSON,
        subject=subject,
        teacher=None,
        audience=None,
        flags=frozenset(),
        source_time=None,
    )


def _revision(**kw) -> Revision:
    base: dict[str, Any] = dict(
        id=1,
        for_date=FOR_DATE,
        weekday=FOR_DATE.weekday(),
        header=None,
        content_hash="h",
        group_hashes={2124: "x"},
        base_audiences={},
        kind="edit",
        changed_groups=[2124],
        diff={},
        parent_revision_id=None,
        status="approved",
        stable_polls=0,
        detected_at=datetime.now(UTC),
        settled_at=None,
        published_at=None,
    )
    base.update(kw)
    return Revision(**base)


def _user(groups: tuple[int]=(2124,), **kw) -> User:
    base: dict[str, Any] = dict(
        user_id=42,
        username="u",
        is_banned=False,
        notifications_enabled=True,
        groups=list(groups),
        created_at=datetime.now(UTC),
        main_group=None,
    )
    base.update(kw)
    return User(**base)


class FakeSender:
    def __init__(self) -> None:
        self.group_schedules = []
        self.teacher_schedules = []
        self.group_calls = []
        self.teacher_calls = []
        self.deleted = []
        self.texts = []
        self.documents = []
        self._next_id = 100

    async def send_group_schedule(self, chat_id, for_date, day, group_id,
                                  mode: str="a", silent: bool=False, diff_lines=None):
        self._next_id += 1
        self.group_schedules.append((chat_id, group_id))
        self.group_calls.append({
            "chat_id": chat_id, "group_id": group_id, "mode": mode,
            "silent": silent, "diff_lines": diff_lines,
        })
        return ChatDelivery(message_id=self._next_id)

    async def send_teacher_schedule(self, chat_id, for_date, day, teacher,
                                    silent: bool=False):
        self._next_id += 1
        self.teacher_schedules.append((chat_id, teacher))
        self.teacher_calls.append({"chat_id": chat_id, "silent": silent})
        return ChatDelivery(message_id=self._next_id)

    async def send_channel_schedule(self, chat_id, for_date, day):
        return None

    async def edit_channel_schedule(self, chat_id, message_id, for_date, day):
        return False

    async def send_chat_schedule(self, chat_id, for_date, day, group_id):
        return ChatDelivery()

    async def delete_message(self, chat_id, message_id) -> None:
        self.deleted.append((chat_id, message_id))

    async def pin_chat_message(self, chat_id, message_id):
        return True

    async def unpin_chat_message(self, chat_id, message_id) -> None:
        pass

    async def send_text(self, chat_id, text: str):
        self.texts.append((chat_id, text))
        return True

    async def send_document(self, chat_id, content, filename, caption: str | None=None):
        self._next_id += 1
        self.documents.append(
            {"chat_id": chat_id, "filename": filename, "caption": caption}
        )
        return ChatDelivery(message_id=self._next_id)

    async def send_recipient_notice(self, chat_id, notice):
        return await self.send_text(chat_id, chat_recipient_notice_text(notice))

    async def send_revision_document(self, chat_id, document):
        return await self.send_document(
            chat_id, document.content, document.filename, revision_xlsx_caption(document)
        )


class FakeSession:
    async def commit(self) -> None:
        pass


class FakeUsersDAO:
    def __init__(self, users: list[User]) -> None:
        self.users = {u.user_id: u for u in users}
        self.blocked: dict[int, bool] = {}

    async def get_all(self):
        return list(self.users.values())

    async def get_delivery_candidates(self):
        return [
            user for user in self.users.values()
            if not user.is_banned and not self.blocked.get(user.user_id, False)
        ]

    async def get_state(self, user_id):
        if user_id not in self.users:
            return None
        return UserDeliveryState(
            user_id=user_id,
            bot_blocked=self.blocked.get(user_id, False),
        )

    async def get_by_id(self, user_id):
        return self.users.get(user_id)

    async def set_bot_blocked(self, user_id, blocked) -> None:
        if user_id in self.users:
            self.blocked[user_id] = blocked

    async def get_schedule_admins(self, creator_id: int):
        return [
            user for user in self.users.values()
            if user.is_effective_schedule_admin(creator_id)
            and not user.is_banned
            and not self.blocked.get(user.user_id, False)
        ]


class FakeGroupChatsDAO:
    def __init__(self, chats=()) -> None:
        self.chats = {c.chat_id: c for c in chats}
        self.disabled: list[int] = []
        self.pin_disabled: list[int] = []

    async def get_active(self):
        return [c for c in self.chats.values() if c.status == "active"]

    async def get_by_id(self, chat_id):
        return self.chats.get(chat_id)

    async def set_status(self, chat_id, status) -> None:
        if status == "disabled":
            self.disabled.append(chat_id)
        self.chats[chat_id].status = status

    async def set_pin_enabled(self, chat_id, enabled: bool) -> None:
        if not enabled:
            self.pin_disabled.append(chat_id)
        self.chats[chat_id].pin_enabled = enabled

    async def set_pinned_messages(self, chat_id, message_ids) -> None:
        self.chats[chat_id].pinned_message_ids = list(message_ids)

    async def update_chat_id(self, old, new):
        return None


class FakeChannelsDAO:
    async def get_enabled(self):
        return []

    async def set_status(self, chat_id, status) -> None:
        pass


class FakeStudyGroupsDAO:
    async def get_all(self):
        return []


class FakeRevisionsDAO:
    def __init__(self, entries, revisions=()) -> None:
        self.entries = entries
        self.revisions = list(revisions)
        self.updated = []

    async def get_entries(self, revision_id):
        if hasattr(self, "entries_by_id") and revision_id in self.entries_by_id:
            return list(self.entries_by_id[revision_id])
        return list(self.entries)

    async def get_by_id(self, revision_id):
        for r in self.revisions:
            if r.id == revision_id:
                return r
        return None

    async def get_published(self, for_date):
        return self._latest(for_date, "published")

    async def get_hidden(self, for_date):
        return self._latest(for_date, "hidden")

    def _latest(self, for_date, status: str):
        found = [r for r in self.revisions if r.for_date == for_date and r.status == status]
        return max(found, key=lambda r: r.id) if found else None

    async def mark_settled(self, revision_id, settled_at) -> None:
        self.updated.append({"settled_at": settled_at})

    async def set_status(self, revision_id, status) -> None:
        self.updated.append({"status": status})

    async def mark_pending_approval(self, revision_id):
        self.updated.append({"status": "pending_approval"})
        return self._by_id(revision_id)

    async def mark_approved(self, revision_id):
        self.updated.append({"status": "approved"})
        revision = self._by_id(revision_id)
        if revision is not None:
            revision.status = "approved"
        return revision

    async def mark_rejected(self, revision_id):
        self.updated.append({"status": "rejected"})
        return self._by_id(revision_id)

    async def mark_published(self, revision_id, published_at):
        self.updated.append({"status": "published", "published_at": published_at})
        revision = self._by_id(revision_id)
        if revision is not None:
            revision.status = "published"
            revision.published_at = published_at
        return revision

    def _by_id(self, revision_id):
        return next((r for r in self.revisions if r.id == revision_id), None)

    async def count_published(self, for_date):
        return sum(
            1 for r in self.revisions
            if r.for_date == for_date and r.status == "published"
        )


class FakeSentMessagesDAO:
    def __init__(self) -> None:
        self.rows: list[SentMessage] = []
        self._next_id = 1

    async def get_for_day(self, chat_id, for_date):
        return [m for m in self.rows
                if m.chat_id == chat_id and m.for_date == for_date]

    async def get_by_date(self, for_date):
        return [m for m in self.rows if m.for_date == for_date]

    async def get_for_revision(self, revision_id, chat_id):
        return [m for m in self.rows
                if m.revision_id == revision_id and m.chat_id == chat_id]

    async def get_for_user_group(self, chat_id, group):
        return [m for m in self.rows
                if m.chat_id == chat_id and group in m.groups]

    async def add(self, revision_id: int, for_date: date, chat_id: int, message_id: int, kind: DeliveryKind,
                  groups: list[str]):
        row = SentMessage(
            id=self._next_id,
            revision_id=revision_id,
            for_date=for_date,
            chat_id=chat_id,
            message_id=message_id,
            kind=kind,
            groups=list(groups),
            sent_at=datetime.now(UTC),
        )
        self._next_id += 1
        self.rows.append(row)
        return row

    async def set_revision(self, row_id, revision_id) -> None:
        pass

    async def remove(self, row_id) -> None:
        self.rows = [m for m in self.rows if m.id != row_id]


class FakeDeliveriesDAO:
    def __init__(self) -> None:
        self.rows: list[Delivery] = []
        self._next_id = 1

    async def ensure(self, revision_id, recipients) -> None:
        for kind, chat_id in recipients:
            if any(d.revision_id == revision_id and d.kind == kind
                   and d.chat_id == chat_id for d in self.rows):
                continue
            self.rows.append(Delivery(
                id=self._next_id,
                revision_id=revision_id,
                kind=kind,
                chat_id=chat_id,
                status=DeliveryStatus.PENDING,
                sent_at=datetime.now(UTC),
            ))
            self._next_id += 1

    async def get_pending(self, revision_id):
        return [d for d in self.rows
                if d.revision_id == revision_id and d.status == DeliveryStatus.PENDING]

    async def set_status(self, delivery_id, status: DeliveryStatus, error=None) -> None:
        for d in self.rows:
            if d.id == delivery_id:
                d.status = status
                d.error = error

    async def reset_for_revision(self, revision_id: int, kinds: tuple[str, str]):
        count = 0
        for d in self.rows:
            if d.revision_id == revision_id and d.kind in kinds:
                d.status = DeliveryStatus.PENDING
                d.error = None
                count += 1
        return count


class FakeNotifier:
    def __init__(self) -> None:
        self.messages = []
        self.reports = []

    async def notify_creator(self, text: str) -> None:
        self.messages.append(text)

    async def notify_revision_report(self, report) -> None:
        self.reports.append(report)

    async def notify_channel_send_failed(self, chat_id) -> None:
        self.messages.append(channel_send_failed_text(chat_id))


CREATOR_ID = 7


class PublishingHarness:
    def __init__(
        self, *, users, entries, sender=None, sent=None, chats=(), revisions=(),
        users_dao=None, group_chats_dao=None, deliveries_dao=None,
    ) -> None:
        self.sender = sender or FakeSender()
        self.session = FakeSession()
        self.users_dao = users_dao or FakeUsersDAO(users)
        self.group_chats_dao = group_chats_dao or FakeGroupChatsDAO(chats)
        self.channels_dao = FakeChannelsDAO()
        self.study_groups_dao = FakeStudyGroupsDAO()
        self.revisions_dao = FakeRevisionsDAO(entries, revisions)
        self.sent_messages_dao = sent or FakeSentMessagesDAO()
        self.deliveries_dao = deliveries_dao or FakeDeliveriesDAO()
        self.notifier = FakeNotifier()
        self.config = RevisionsConfig(send_delay_seconds=0)
        self.schedule_catalog = ScheduleCatalog(
            cast(RevisionReadRepository, self.revisions_dao),
            cast(StudyGroupRepository, self.study_groups_dao),
            cast(LessonTimingResolver, None),
            ZoneInfo(self.config.update_timezone),
            CREATOR_ID,
        )
        self.group_chat_delivery = GroupChatDeliveryService(
            self.sender,
            self.group_chats_dao,
            self.group_chats_dao,
            self.sent_messages_dao,
            self.config,
        )
        self.channel_delivery = ChannelDeliveryService(
            self.sender, self.channels_dao, self.sent_messages_dao,
            self.notifier, self.config,
        )
        self.direct_delivery = DirectMessageDeliveryService(
            self.sender, self.users_dao, self.users_dao, self.sent_messages_dao
        )
        self.delivery_executor = RevisionDeliveryExecutor(
            self.session,
            self.deliveries_dao,
            self.group_chats_dao,
            self.channel_delivery,
            self.group_chat_delivery,
            self.direct_delivery,
            self.config,
        )
        self.xlsx_distribution = XlsxDistributionService(
            self.sender,
            self.session,
            self.users_dao,
            self.users_dao,
            self.revisions_dao,
            self.notifier,
            self.config,
            CreatorConfig(CREATOR_ID),
            None,
        )
        transitions = RevisionTransitions(self.revisions_dao)
        prepare = PreparePublication(
            self.session,
            self.channels_dao,
            self.group_chats_dao,
            self.users_dao,
            self.deliveries_dao,
            self.schedule_catalog,
            TeacherChangeDetector(self.revisions_dao, self.schedule_catalog),
            transitions,
        )
        finalize = FinalizePublication(
            self.session,
            transitions,
            self.notifier,
            self.config,
        )
        self.publish_interactor = PublishRevision(
            prepare,
            self.delivery_executor,
            finalize,
            self.xlsx_distribution,
        )
        self.withdraw_interactor = WithdrawDay(
            self.sender,
            self.session,
            self.revisions_dao,
            self.sent_messages_dao,
            self.config,
            CREATOR_ID,
        )

    async def _publish(self, revision: Revision, force_all_groups: bool=False) -> None:
        if revision not in self.revisions_dao.revisions:
            self.revisions_dao.revisions.append(revision)
        await self.publish_interactor.execute(revision, force_all_groups)

    async def _withdraw(self, for_date: date) -> None:
        await self.withdraw_interactor.execute(for_date)

    async def day_schedule(self, for_date: date, viewer_id: int | None=None):
        return await self.schedule_catalog.day_schedule(for_date, viewer_id)


def make_service(*, users=(_user(),), entries=(_lesson(),),
                 sender=None, sent=None, chats=(), revisions=(),
                 users_dao=None, group_chats_dao=None, deliveries_dao=None) -> PublishingHarness:
    return PublishingHarness(
        users=users, entries=entries, sender=sender, sent=sent,
        chats=chats, revisions=revisions, users_dao=users_dao,
        group_chats_dao=group_chats_dao, deliveries_dao=deliveries_dao,
    )


def test_publish_delivers_to_subscribed_user() -> None:
    asyncio.run(_test_publish_delivers_to_subscribed_user())


async def _test_publish_delivers_to_subscribed_user() -> None:
    sender = FakeSender()
    service = make_service(sender=sender)
    await service._publish(_revision())
    assert sender.group_schedules == [(42, 2124)]


def test_publish_idempotent_no_duplicate_sends() -> None:
    asyncio.run(_test_publish_idempotent_no_duplicate_sends())


async def _test_publish_idempotent_no_duplicate_sends() -> None:
    sender = FakeSender()
    service = make_service(sender=sender)
    rev = _revision()
    await service._publish(rev)
    await service._publish(rev)
    assert sender.group_schedules == [(42, 2124)]


def test_publish_skips_already_sent_groups() -> None:
    asyncio.run(_test_publish_skips_already_sent_groups())


async def _test_publish_skips_already_sent_groups() -> None:
    sent = FakeSentMessagesDAO()
    await sent.add(1, FOR_DATE, 42, 555, "dm", ["2124"])
    sender = FakeSender()
    service = make_service(sender=sender, sent=sent)
    await service._publish(_revision())
    assert sender.group_schedules == []


def test_publish_skips_unsubscribed_and_banned() -> None:
    asyncio.run(_test_publish_skips_unsubscribed_and_banned())


async def _test_publish_skips_unsubscribed_and_banned() -> None:
    sender = FakeSender()
    service = make_service(
        users=(_user(groups=(9999,)), _user(is_banned=True, user_id=7)),
        sender=sender,
    )
    await service._publish(_revision())
    assert sender.group_schedules == []


def test_badrequest_failure_does_not_disable_chat() -> None:
    asyncio.run(_test_badrequest_failure_does_not_disable_chat())


async def _test_badrequest_failure_does_not_disable_chat() -> None:
    class BadRequestSender(FakeSender):
        async def send_chat_schedule(self, chat_id, for_date, day, group_id):
            return ChatDelivery(failed=True)

    chat = GroupChat(
        chat_id=-100,
        title="t",
        status="active",
        study_groups=[2124],
        pin_enabled=False,
        pinned_message_ids=[],
        added_by_user_id=1,
        configured_by_user_id=None,
        created_at=datetime.now(UTC),
    )
    chats = FakeGroupChatsDAO([chat])
    service = make_service(
        users=(), sender=BadRequestSender(), group_chats_dao=chats
    )
    result, _ = await service.group_chat_delivery.deliver(
        chat, FOR_DATE, await service.day_schedule(FOR_DATE),
        _revision(), [2124],
    )
    assert result == "failed"
    assert chats.disabled == []


def test_forbidden_disables_chat() -> None:
    asyncio.run(_test_forbidden_disables_chat())


async def _test_forbidden_disables_chat() -> None:
    class ForbiddenSender(FakeSender):
        async def send_chat_schedule(self, chat_id, for_date, day, group_id):
            return ChatDelivery(failed=True, forbidden=True)

    chat = GroupChat(
        chat_id=-100,
        title="t",
        status="active",
        study_groups=[2124],
        pin_enabled=False,
        pinned_message_ids=[],
        added_by_user_id=1,
        configured_by_user_id=None,
        created_at=datetime.now(UTC),
    )
    chats = FakeGroupChatsDAO([chat])
    service = make_service(
        users=(), sender=ForbiddenSender(), group_chats_dao=chats
    )
    result, _ = await service.group_chat_delivery.deliver(
        chat, FOR_DATE, await service.day_schedule(FOR_DATE),
        _revision(), [2124],
    )
    assert result == "failed"
    assert chats.disabled == [-100]


class _Channel:
    def __init__(self, chat_id: int) -> None:
        self.chat_id = chat_id


class _ChannelsDAO(FakeChannelsDAO):
    async def get_enabled(self):
        return [_Channel(-500)]


class _ChannelSender(FakeSender):
    def __init__(self) -> None:
        super().__init__()
        self.events = []

    async def send_channel_schedule(self, chat_id, for_date, day):
        self.events.append(("send", chat_id))
        return 900

    async def edit_channel_schedule(self, chat_id, message_id, for_date, day):
        self.events.append(("edit", message_id))
        return True

    async def delete_message(self, chat_id, message_id) -> None:
        self.events.append(("delete", message_id))


def test_channel_always_resends_and_deletes_old() -> None:
    asyncio.run(_test_channel_always_resends_and_deletes_old())


async def _test_channel_always_resends_and_deletes_old() -> None:
    sent = FakeSentMessagesDAO()
    await sent.add(0, FOR_DATE, -500, 777, "channel", ["2124"])
    sender = _ChannelSender()
    service = make_service(users=(), sender=sender, sent=sent)
    service.channels_dao = _ChannelsDAO()
    service.publish_interactor.prepare.channels_dao = service.channels_dao
    await service._publish(_revision())
    assert sender.events == [("send", -500), ("delete", 777)]
    assert [m.message_id for m in sent.rows] == [900]


class _OrderSender(FakeSender):
    def __init__(self) -> None:
        super().__init__()
        self.events = []

    async def send_group_schedule(self, chat_id, for_date, day, group_id,
                                  mode: str="a", silent: bool=False, diff_lines=None):
        self.events.append(("send", group_id))
        return await super().send_group_schedule(
            chat_id, for_date, day, group_id, mode, silent, diff_lines
        )

    async def delete_message(self, chat_id, message_id) -> None:
        self.events.append(("delete", message_id))


def test_dm_deletes_old_right_after_each_new_group() -> None:
    asyncio.run(_test_dm_deletes_old_right_after_each_new_group())


async def _test_dm_deletes_old_right_after_each_new_group() -> None:
    sent = FakeSentMessagesDAO()
    await sent.add(0, FOR_DATE, 42, 11, "dm", ["2124"])
    await sent.add(0, FOR_DATE, 42, 12, "dm", ["3124"])
    sender = _OrderSender()
    service = make_service(
        users=(_user(groups=(2124, 3124)),),
        entries=(_lesson(2124), _lesson(3124)),
        sender=sender, sent=sent,
    )
    await service._publish(_revision(changed_groups=[2124, 3124]))
    assert sender.events == [
        ("send", 2124), ("delete", 11), ("send", 3124), ("delete", 12),
    ]


def test_only_changed_group_is_sent_to_multi_group_user() -> None:
    asyncio.run(_test_only_changed_group_is_sent_to_multi_group_user())


async def _test_only_changed_group_is_sent_to_multi_group_user() -> None:
    sent = FakeSentMessagesDAO()
    await sent.add(0, FOR_DATE, 42, 11, "dm", ["2124"])
    sender = _OrderSender()
    service = make_service(
        users=(_user(groups=(2124, 3124)),),
        entries=(_lesson(2124), _lesson(3124)),
        sender=sender, sent=sent,
    )
    await service._publish(_revision(changed_groups=[3124]))
    assert sender.group_schedules == [(42, 3124)]
    assert ("delete", 11) not in sender.events
    assert any(m.message_id == 11 for m in sent.rows)


def test_publish_sends_report_to_creator_with_stats() -> None:
    asyncio.run(_test_publish_sends_report_to_creator_with_stats())


async def _test_publish_sends_report_to_creator_with_stats() -> None:
    service = make_service(users=(_user(), _user(user_id=43)))
    await service._publish(_revision())
    assert len(service.notifier.reports) == 1
    report = service.notifier.reports[0]
    assert report.revision.id == 1
    assert report.users == (2, 0) and report.chats == (0, 0)


def test_withdraw_deletes_everything_but_creator_messages() -> None:
    asyncio.run(_test_withdraw_deletes_everything_but_creator_messages())


async def _test_withdraw_deletes_everything_but_creator_messages() -> None:
    sent = FakeSentMessagesDAO()
    await sent.add(1, FOR_DATE, -100, 10, "channel", ["2124"])
    await sent.add(1, FOR_DATE, -200, 20, "chat", ["2124"])
    await sent.add(1, FOR_DATE, 42, 30, "dm", ["2124"])
    await sent.add(1, FOR_DATE, CREATOR_ID, 40, "dm", ["2124"])
    await sent.add(2, date(2026, 11, 6), 42, 50, "dm", ["2124"])
    sender = FakeSender()
    service = make_service(sender=sender, sent=sent)

    await service._withdraw(FOR_DATE)

    assert sender.deleted == [(-100, 10), (-200, 20), (42, 30)]
    assert [m.message_id for m in sent.rows] == [40, 50]


def test_hidden_day_visible_only_to_creator() -> None:
    asyncio.run(_test_hidden_day_visible_only_to_creator())


async def _test_hidden_day_visible_only_to_creator() -> None:
    service = make_service(
        revisions=[_revision(status="hidden", published_at=datetime.now(UTC))]
    )

    assert (await service.day_schedule(FOR_DATE)).by_group == {}
    assert (await service.day_schedule(FOR_DATE, 42)).by_group == {}
    day = await service.day_schedule(FOR_DATE, CREATOR_ID)
    assert set(day.by_group) == {2124}
    assert day.hidden


def test_withdraw_skips_day_republished_in_same_cycle() -> None:
    asyncio.run(_test_withdraw_skips_day_republished_in_same_cycle())


async def _test_withdraw_skips_day_republished_in_same_cycle() -> None:
    sent = FakeSentMessagesDAO()
    await sent.add(37, FOR_DATE, -100, 10, "channel", ["2124"])
    await sent.add(37, FOR_DATE, 42, 30, "dm", ["2124"])
    sender = FakeSender()
    service = make_service(
        sender=sender, sent=sent,
        revisions=[_revision(id=35, status="hidden"), _revision(id=37, status="published")],
    )

    await service._withdraw(FOR_DATE)

    assert sender.deleted == []
    assert len(sent.rows) == 2

class ForbiddenDmSender(FakeSender):
    async def send_group_schedule(self, chat_id, for_date, day, group_id,
                                  mode: str="a", silent: bool=False, diff_lines=None):
        return ChatDelivery(failed=True, forbidden=True, error="forbidden: bot was blocked by the user")


def test_dm_forbidden_marks_user_bot_blocked() -> None:
    asyncio.run(_test_dm_forbidden_marks_user_bot_blocked())


async def _test_dm_forbidden_marks_user_bot_blocked() -> None:
    user = User(user_id=42, username=None, is_banned=False, notifications_enabled=True,
                groups=[2124], created_at=datetime.now(UTC))
    users = FakeUsersDAO([user])
    deliveries = FakeDeliveriesDAO()
    service = make_service(
        users=(), sender=ForbiddenDmSender(), users_dao=users,
        deliveries_dao=deliveries,
    )
    await service._publish(_revision(kind="edit"))
    assert users.blocked[42] is True
    failed = [d for d in deliveries.rows if d.kind == "dm"]
    assert failed and all(d.status == "failed" for d in failed)
    assert any("blocked" in (d.error or "") for d in failed)


def test_bot_blocked_user_not_in_recipients() -> None:
    asyncio.run(_test_bot_blocked_user_not_in_recipients())


async def _test_bot_blocked_user_not_in_recipients() -> None:
    user = User(user_id=42, username=None, is_banned=False, notifications_enabled=True,
                groups=[2124], created_at=datetime.now(UTC))
    sender = FakeSender()
    deliveries = FakeDeliveriesDAO()
    blocked_users = FakeUsersDAO([user])
    blocked_users.blocked[42] = True
    service = make_service(
        users=(), sender=sender, users_dao=blocked_users,
        deliveries_dao=deliveries,
    )
    await service._publish(_revision(kind="edit"))
    assert not [d for d in deliveries.rows if d.kind == "dm"]
    assert sender.group_schedules == []



def _teacher_lesson(teacher: str, group_id: int=2124, position: int=1, subject: str="Математика", **kw) -> ResolvedLesson:
    return replace(
        _lesson(group_id=group_id, subject=subject),
        position=position,
        teacher=teacher,
        **kw,
    )


def test_teacher_subscriber_gets_schedule_on_new_revision() -> None:
    asyncio.run(_test_teacher_subscriber_gets_schedule_on_new_revision())


async def _test_teacher_subscriber_gets_schedule_on_new_revision() -> None:
    sender = FakeSender()
    user = _user(groups=(), teachers=["Сучкевич Д.А."])
    entries = [_teacher_lesson("Сучкевич Д.А.")]
    service = make_service(sender=sender, users=(user,), entries=entries)
    await service._publish(_revision(kind="new"))
    assert sender.teacher_schedules == [(42, "Сучкевич Д.А.")]
    assert sender.group_schedules == []


def test_teacher_not_notified_when_unchanged_in_edit() -> None:
    asyncio.run(_test_teacher_not_notified_when_unchanged_in_edit())


async def _test_teacher_not_notified_when_unchanged_in_edit() -> None:
    sender = FakeSender()
    user = _user(groups=(), teachers=["Сучкевич Д.А."])
    entries = [_teacher_lesson("Сучкевич Д.А.")]
    parent = _revision(id=1, kind="new", status="published")
    service = make_service(
        sender=sender, users=(user,), entries=entries, revisions=[parent],
    )
    # entries одинаковые для parent и текущей ревизии — препод не изменился
    edit = _revision(id=2, kind="edit", parent_revision_id=1)
    await service._publish(edit)
    assert sender.teacher_schedules == []


def test_teacher_notified_when_lessons_changed_in_edit() -> None:
    asyncio.run(_test_teacher_notified_when_lessons_changed_in_edit())


async def _test_teacher_notified_when_lessons_changed_in_edit() -> None:
    sender = FakeSender()
    user = _user(groups=(), teachers=["Сучкевич Д.А."])
    parent = _revision(id=1, kind="new", status="published")
    service = make_service(sender=sender, users=(user,), revisions=[parent])
    service.revisions_dao.entries_by_id = {
        1: [_teacher_lesson("Сучкевич Д.А.", position=1)],
        2: [_teacher_lesson("Сучкевич Д.А.", position=2)],
    }
    edit = _revision(id=2, kind="edit", parent_revision_id=1)
    await service._publish(edit)
    assert sender.teacher_schedules == [(42, "Сучкевич Д.А.")]


def test_teacher_delivery_idempotent() -> None:
    asyncio.run(_test_teacher_delivery_idempotent())


async def _test_teacher_delivery_idempotent() -> None:
    sender = FakeSender()
    user = _user(groups=(), teachers=["Сучкевич Д.А."])
    entries = [_teacher_lesson("Сучкевич Д.А.")]
    service = make_service(sender=sender, users=(user,), entries=entries)
    revision = _revision(kind="new")
    await service._publish(revision)
    await service._publish(revision)
    assert sender.teacher_schedules == [(42, "Сучкевич Д.А.")]


def test_banned_teacher_subscriber_not_notified() -> None:
    asyncio.run(_test_banned_teacher_subscriber_not_notified())


async def _test_banned_teacher_subscriber_not_notified() -> None:
    sender = FakeSender()
    user = _user(groups=(), teachers=["Сучкевич Д.А."], is_banned=True)
    entries = [_teacher_lesson("Сучкевич Д.А.")]
    service = make_service(sender=sender, users=(user,), entries=entries)
    await service._publish(_revision(kind="new"))
    assert sender.teacher_schedules == []


def test_force_all_groups_resends_only_to_missing() -> None:
    asyncio.run(_test_force_all_groups_resends_only_to_missing())


async def _test_force_all_groups_resends_only_to_missing() -> None:
    sender = FakeSender()
    have = _user(user_id=42)
    missing = _user(user_id=43)
    entries = [_lesson()]
    sent = FakeSentMessagesDAO()
    service = make_service(sender=sender, users=(have, missing), entries=entries, sent=sent)
    revision = _revision(kind="edit")
    # паблишим обычно — оба получают
    await service._publish(revision)
    assert sorted(set(sender.group_schedules)) == [(42, 2124), (43, 2124)]
    # юзер 42 "потерял" сообщение — сносим его sent_messages
    sent.rows = [m for m in sent.rows if m.chat_id != 42]
    sender.group_schedules.clear()
    # ресылка: resend_day ресетит deliveries, force_all_groups шлёт по всем группам;
    # ушло только 42, у 43 дедуп по sent_messages
    await service.deliveries_dao.reset_for_revision(revision.id, ("dm", "chat"))
    await service._publish(revision, force_all_groups=True)
    assert sender.group_schedules == [(42, 2124)]


def test_quiet_user_still_receives_but_silent() -> None:
    asyncio.run(_test_quiet_user())


async def _test_quiet_user() -> None:
    user = _user(notifications_enabled=False)
    sender = FakeSender()
    service = make_service(sender=sender, users=(user,))
    await service._publish(_revision(kind="edit"))
    assert sender.group_schedules == [(42, 2124)]
    assert sender.group_calls[0]["silent"] is True


def test_loud_user_receives_with_sound() -> None:
    asyncio.run(_test_loud_user())


async def _test_loud_user() -> None:
    user = _user(notifications_enabled=True)
    sender = FakeSender()
    service = make_service(sender=sender, users=(user,))
    await service._publish(_revision(kind="edit"))
    assert sender.group_calls[0]["silent"] is False


def test_edit_passes_diff_lines_for_user_group() -> None:
    asyncio.run(_test_diff_lines())


async def _test_diff_lines() -> None:
    from timetabler.domain.revisions import LessonDiffFacts, LessonDiffLine
    user = _user()
    sender = FakeSender()
    service = make_service(sender=sender, users=(user,))
    diff = {2124: [LessonDiffLine(2, None, LessonDiffFacts("Математика", None, None, None), LessonDiffFacts("Физика", None, None, None))]}
    await service._publish(_revision(kind="edit", diff=diff))
    assert sender.group_calls[0]["diff_lines"] == [
        LessonDiffLine(2, None, LessonDiffFacts("Математика", None, None, None), LessonDiffFacts("Физика", None, None, None))
    ]


def test_new_revision_passes_no_diff_lines() -> None:
    asyncio.run(_test_new_no_diff())


async def _test_new_no_diff() -> None:
    user = _user()
    sender = FakeSender()
    service = make_service(sender=sender, users=(user,))
    await service._publish(_revision(kind="new"))
    assert sender.group_calls[0]["diff_lines"] is None


def test_per_group_subgroup_mode_used() -> None:
    asyncio.run(_test_per_group_mode())


async def _test_per_group_mode() -> None:
    user = _user(
        groups=(2124, 2125),
        subgroup_modes={2124: SubgroupMode.FIRST},
    )
    sender = FakeSender()
    entries = [_lesson(2124), _lesson(2125)]
    service = make_service(sender=sender, users=(user,), entries=entries)
    await service._publish(_revision(kind="edit", changed_groups=[2124, 2125]))
    modes = {c["group_id"]: c["mode"] for c in sender.group_calls}
    assert modes == {2124: "1", 2125: "a"}


def test_mode_for_defaults_to_all() -> None:
    user = _user()
    assert user.mode_for(2124) == "a"
    user2 = _user(subgroup_modes={2124: SubgroupMode.SECOND})
    assert user2.mode_for(2124) == "2"
    assert user2.mode_for(9999) == "a"


def test_xlsx_distribution_targets_schedule_admins_and_creator() -> None:
    asyncio.run(_test_xlsx_distribution_targets_schedule_admins_and_creator())


async def _test_xlsx_distribution_targets_schedule_admins_and_creator() -> None:
    class FakeSheetExporter:
        async def export_xlsx(self, for_date):
            return b"xlsx"

    creator = _user(user_id=CREATOR_ID, groups=())
    admin = _user(user_id=99, username="admin", groups=(), is_schedule_admin=True)
    regular = _user(user_id=100, username="regular", groups=())
    sender = FakeSender()
    rev = _revision(status="published", kind="new")
    service = make_service(
        users=(creator, admin, regular), sender=sender, revisions=[rev]
    )
    service.xlsx_distribution.sheets_service = FakeSheetExporter()

    await service.xlsx_distribution.send_for_revision(rev)

    assert {doc["chat_id"] for doc in sender.documents} == {CREATOR_ID, 99}


def test_deliver_xlsx_sends_document_with_change_number() -> None:
    asyncio.run(_test_deliver_xlsx())


async def _test_deliver_xlsx() -> None:
    sender = FakeSender()
    rev = _revision(status="published", kind="new")
    service = make_service(sender=sender, revisions=[rev])
    await service.xlsx_distribution.deliver(rev, [_user()], b"xlsx-bytes")
    assert len(sender.documents) == 1
    doc = sender.documents[0]
    assert doc["chat_id"] == 42
    assert doc["filename"] == "schedule_05.11.2026.xlsx"
    assert "Изменение №0" in doc["caption"]
    assert "05.11.2026" in doc["caption"]


def test_deliver_xlsx_marks_blocked_user() -> None:
    asyncio.run(_test_deliver_xlsx_blocked())


async def _test_deliver_xlsx_blocked() -> None:
    class DocForbiddenSender(FakeSender):
        async def send_document(self, chat_id, content, filename, caption=None):
            return ChatDelivery(failed=True, forbidden=True)

    user = _user()
    sender = DocForbiddenSender()
    rev = _revision(status="published", kind="edit")
    prev = _revision(id=0, status="published", kind="new")
    service = make_service(
        sender=sender, users=(user,), revisions=[prev, rev]
    )
    await service.xlsx_distribution.deliver(rev, [user], b"x")
    assert service.users_dao.blocked[user.user_id] is True
    assert sender.documents == []
