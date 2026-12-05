from datetime import date

from timetabler.application.models import DeliveryKind
from timetabler.application.ports.repositories import (
    DeliveryRepository,
    RevisionReadRepository,
)
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision


class ResendDay:
    def __init__(
        self,
        uow: UnitOfWork,
        revisions_dao: RevisionReadRepository,
        deliveries_dao: DeliveryRepository,
        publish_revision: PublishRevision,
    ) -> None:
        self.uow = uow
        self.revisions_dao = revisions_dao
        self.deliveries_dao = deliveries_dao
        self.publish_revision = publish_revision

    async def execute(self, for_date: date) -> int | None:
        revision = await self.revisions_dao.get_published(for_date)
        if revision is None:
            return None
        await self.deliveries_dao.reset_for_revision(
            revision.id, (DeliveryKind.DM, DeliveryKind.CHAT)
        )
        await self.uow.commit()
        await self.publish_revision.execute(revision, force_all_groups=True)
        return revision.id
