from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.models import DeliveryKind
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.infrastructure.database.dao import DeliveriesDAO, RevisionsDAO


class ResendDay:
    def __init__(
        self,
        session: AsyncSession,
        revisions_dao: RevisionsDAO,
        deliveries_dao: DeliveriesDAO,
        publish_revision: PublishRevision,
    ) -> None:
        self.session = session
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
        await self.session.commit()
        await self.publish_revision.execute(revision, force_all_groups=True)
        return revision.id
