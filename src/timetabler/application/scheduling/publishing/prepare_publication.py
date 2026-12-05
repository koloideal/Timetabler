import logging
from dataclasses import dataclass

from timetabler.application.models import DeliveryKind
from timetabler.application.ports.repositories import (
    ChannelRepository,
    DeliveryRepository,
    GroupChatLookupRepository,
    UserDeliveryAudienceRepository,
)
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.publishing.planning import (
    BroadcastAudience,
    select_broadcast_audience,
)
from timetabler.application.scheduling.publishing.teacher_changes import TeacherChangeDetector
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import Revision, RevisionKind, RevisionStatus
from timetabler.domain.schedule import DaySchedule


@dataclass(frozen=True)
class PublicationPlan:
    revision: Revision
    day: DaySchedule
    changed: set[int]
    changed_teachers: set[str]
    audience: BroadcastAudience


def changed_revision_groups(revision: Revision, day: DaySchedule) -> set[int]:
    changed = set(revision.changed_groups)
    if not changed and revision.kind == RevisionKind.NEW:
        return set(day.by_group)
    return changed


class PreparePublication:
    def __init__(
        self,
        uow: UnitOfWork,
        channels_dao: ChannelRepository,
        group_chats_dao: GroupChatLookupRepository,
        users_dao: UserDeliveryAudienceRepository,
        deliveries_dao: DeliveryRepository,
        schedule_catalog: ScheduleCatalog,
        teacher_changes: TeacherChangeDetector,
        transitions: RevisionTransitions,
    ) -> None:
        self.uow = uow
        self.channels_dao = channels_dao
        self.group_chats_dao = group_chats_dao
        self.users_dao = users_dao
        self.deliveries_dao = deliveries_dao
        self.schedule_catalog = schedule_catalog
        self.teacher_changes = teacher_changes
        self.transitions = transitions
        self._events = logging.getLogger("events")

    async def execute(
        self, revision: Revision, force_all_groups: bool = False
    ) -> PublicationPlan:
        if revision.status == RevisionStatus.PENDING_APPROVAL:
            revision = await self.transitions.confirm(revision)
        day = await self.schedule_catalog.revision_schedule(revision)
        if force_all_groups:
            changed = set(day.by_group)
            changed_teachers = {
                lesson.teacher
                for lessons in day.by_group.values()
                for lesson in lessons
                if lesson.teacher
            }
        else:
            changed = changed_revision_groups(revision, day)
            changed_teachers = await self.teacher_changes.changed_teachers(revision, day)

        audience = select_broadcast_audience(
            await self.channels_dao.get_enabled(),
            await self.group_chats_dao.get_active(),
            await self.users_dao.get_delivery_candidates(),
            changed,
            changed_teachers,
        )
        await self.deliveries_dao.ensure(revision.id, audience.recipients)
        await self.uow.commit()

        planned = audience.planned
        self._events.info(
            "📬 Ревизия #%s на %s: рассылаю — каналов %s, групповых чатов %s, юзеров %s (группы %s)",
            revision.id,
            revision.for_date.strftime("%d.%m.%Y"),
            planned[DeliveryKind.CHANNEL],
            planned[DeliveryKind.CHAT],
            planned[DeliveryKind.DM],
            sorted(changed),
        )
        return PublicationPlan(
            revision=revision,
            day=day,
            changed=changed,
            changed_teachers=changed_teachers,
            audience=audience,
        )
