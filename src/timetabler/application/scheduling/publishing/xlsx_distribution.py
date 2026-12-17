import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from timetabler.application.config import CreatorConfig, RevisionsConfig
from timetabler.application.exceptions import SheetAccessError
from timetabler.application.models import RevisionXlsxDocument
from timetabler.application.ports import CreatorNotifier, RevisionDocumentSender
from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    UserDeliveryAudienceRepository,
    UserDeliveryStateRepository,
)
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.domain.revisions import Revision
from timetabler.domain.users import User


class XlsxDistributionService:
    def __init__(
        self,
        sender: RevisionDocumentSender,
        uow: UnitOfWork,
        users_dao: UserDeliveryAudienceRepository,
        delivery_states: UserDeliveryStateRepository,
        revisions_dao: RevisionReadRepository,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
        creator_config: CreatorConfig,
        sheets_service: SheetsService,
    ) -> None:
        self.sender = sender
        self.uow = uow
        self.users_dao = users_dao
        self.delivery_states = delivery_states
        self.revisions_dao = revisions_dao
        self.notifier = notifier
        self.config = config
        self.creator_id = creator_config.creator_id
        self.sheets_service = sheets_service
        self._events = logging.getLogger("events")

    async def send_for_revision(self, revision: Revision) -> None:
        recipients = await self.users_dao.get_schedule_admins(self.creator_id)
        if not recipients:
            return
        try:
            content = await self.sheets_service.export_xlsx(revision.for_date)
        except SheetAccessError as e:
            await self.notifier.notify_error(
                "📊 XLSX-рассылка", f"не удалось экспортировать таблицу: {e}"
            )
            return
        if content is None:
            return
        await self.deliver(revision, recipients, content)

    async def deliver(
        self, revision: Revision, recipients: list[User], content: bytes
    ) -> None:
        number = await self.revisions_dao.count_published(revision.for_date) - 1
        tz = ZoneInfo(self.config.update_timezone)
        moment = (
            revision.published_at.astimezone(tz)
            if revision.published_at is not None
            else datetime.now(tz)
        )
        filename = f"schedule_{revision.for_date.strftime('%d.%m.%Y')}.xlsx"
        document = RevisionXlsxDocument(
            content=content,
            filename=filename,
            for_date=revision.for_date,
            updated_at=moment,
            change_number=number,
        )
        sent = 0
        for user in recipients:
            delivery = await self.sender.send_revision_document(user.user_id, document)
            if delivery.forbidden:
                await self.delivery_states.set_bot_blocked(user.user_id, True)
                await self.uow.commit()
            elif delivery.message_id is not None:
                sent += 1
            await asyncio.sleep(self.config.send_delay_seconds)
        self._events.info(
            "📊 XLSX ревизии #%s на %s: отправлено %s/%s (изменение №%s)",
            revision.id,
            revision.for_date.strftime("%d.%m.%Y"),
            sent,
            len(recipients),
            number,
        )
