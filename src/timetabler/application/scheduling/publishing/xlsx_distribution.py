import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.ports import CreatorNotifier, ScheduleSender
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.domain.revisions import Revision
from timetabler.domain.users import User
from timetabler.infrastructure.config.app import RevisionsConfig
from timetabler.infrastructure.database.dao import RevisionsDAO, UsersDAO
from timetabler.infrastructure.sheets import SheetAccessError


class XlsxDistributionService:
    def __init__(
        self,
        sender: ScheduleSender,
        session: AsyncSession,
        users_dao: UsersDAO,
        revisions_dao: RevisionsDAO,
        notifier: CreatorNotifier,
        config: RevisionsConfig,
        sheets_service: SheetsService | None,
    ) -> None:
        self.sender = sender
        self.session = session
        self.users_dao = users_dao
        self.revisions_dao = revisions_dao
        self.notifier = notifier
        self.config = config
        self.sheets_service = sheets_service
        self._events = logging.getLogger("events")

    async def send_for_revision(self, revision: Revision) -> None:
        if self.sheets_service is None:
            return
        recipients = await self.users_dao.get_xlsx_recipients()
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
        caption = (
            f"📊 <b>Расписание на {revision.for_date.strftime('%d.%m.%Y')}</b>\n"
            f"Обновлено: {moment.strftime('%d.%m в %H:%M')}\n"
            f"Изменение №{number}"
        )
        filename = f"schedule_{revision.for_date.strftime('%d.%m.%Y')}.xlsx"
        sent = 0
        for user in recipients:
            delivery = await self.sender.send_document(
                user.user_id, content, filename, caption
            )
            if delivery.forbidden:
                await self.users_dao.set_bot_blocked(user.user_id, True)
                await self.session.commit()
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
