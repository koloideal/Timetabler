import logging
from datetime import UTC, datetime
from time import monotonic
from zoneinfo import ZoneInfo

from timetabler.application.config import RevisionsConfig
from timetabler.application.exceptions import NotificationError
from timetabler.application.models import DeliveryKind, PublishReport
from timetabler.application.ports import CreatorNotifier
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.revisions import Revision


class FinalizePublication:
    def __init__(
        self,
        uow: UnitOfWork,
        transitions: RevisionTransitions,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
    ) -> None:
        self.uow = uow
        self.transitions = transitions
        self.notifier = notifier
        self.config = config
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")

    async def execute(
        self,
        revision: Revision,
        stats: dict[DeliveryKind, list[int]],
        started: float,
    ) -> Revision:
        revision = await self.transitions.publish(
            revision,
            datetime.now(ZoneInfo(self.config.update_timezone)),
        )
        await self.uow.commit()

        failed = sum(errors for _, errors in stats.values())
        total_age = int((datetime.now(UTC) - revision.detected_at).total_seconds())
        seconds = monotonic() - started
        self._events.info(
            "📤 Ревизия #%s на %s опубликована: каналов %s, чатов %s, юзеров %s%s — рассылка %.1f с, %s с после обнаружения",
            revision.id,
            revision.for_date.strftime("%d.%m.%Y"),
            stats[DeliveryKind.CHANNEL][0],
            stats[DeliveryKind.CHAT][0],
            stats[DeliveryKind.DM][0],
            f", ошибок {failed} (каналов {stats[DeliveryKind.CHANNEL][1]}, чатов {stats[DeliveryKind.CHAT][1]}, юзеров {stats[DeliveryKind.DM][1]})" if failed else "",
            seconds,
            total_age,
        )
        try:
            await self.notifier.notify_revision_report(
                PublishReport(
                    revision=revision,
                    seconds=seconds,
                    age_seconds=total_age,
                    channels=(stats[DeliveryKind.CHANNEL][0], stats[DeliveryKind.CHANNEL][1]),
                    chats=(stats[DeliveryKind.CHAT][0], stats[DeliveryKind.CHAT][1]),
                    users=(stats[DeliveryKind.DM][0], stats[DeliveryKind.DM][1]),
                )
            )
        except NotificationError:
            self._logger.exception("Cannot send revision report to creator")
        return revision
