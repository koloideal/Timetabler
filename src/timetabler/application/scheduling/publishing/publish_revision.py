import logging
from time import monotonic

from timetabler.application.scheduling.publishing.finalize_publication import FinalizePublication
from timetabler.application.scheduling.publishing.prepare_publication import PreparePublication
from timetabler.application.scheduling.publishing.revision_delivery import RevisionDeliveryExecutor
from timetabler.application.scheduling.publishing.xlsx_distribution import XlsxDistributionService
from timetabler.domain.revisions import Revision


class PublishRevision:
    def __init__(
        self,
        prepare: PreparePublication,
        delivery_executor: RevisionDeliveryExecutor,
        finalize: FinalizePublication,
        xlsx_distribution: XlsxDistributionService,
    ) -> None:
        self.prepare = prepare
        self.delivery_executor = delivery_executor
        self.finalize = finalize
        self.xlsx_distribution = xlsx_distribution
        self._logger = logging.getLogger(__name__)

    async def execute(self, revision: Revision, force_all_groups: bool = False) -> None:
        started = monotonic()
        plan = await self.prepare.execute(revision, force_all_groups)
        stats = await self.delivery_executor.execute(
            plan.revision,
            plan.day,
            plan.audience,
            plan.changed,
            plan.changed_teachers,
        )
        published = await self.finalize.execute(plan.revision, stats, started)
        try:
            await self.xlsx_distribution.send_for_revision(published)
        except Exception:
            self._logger.exception("Cannot send schedule xlsx to recipients")
