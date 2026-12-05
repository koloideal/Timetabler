import asyncio
import logging
from datetime import date

from timetabler.application.config import RevisionsConfig
from timetabler.application.ports import MessageMaintenanceSender
from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    SentMessageRepository,
)
from timetabler.application.ports.unit_of_work import UnitOfWork


class WithdrawDay:
    def __init__(
        self,
        sender: MessageMaintenanceSender,
        uow: UnitOfWork,
        revisions_dao: RevisionReadRepository,
        sent_messages_dao: SentMessageRepository,
        config: RevisionsConfig,
        creator_id: int,
    ) -> None:
        self.sender = sender
        self.uow = uow
        self.revisions_dao = revisions_dao
        self.sent_messages_dao = sent_messages_dao
        self.config = config
        self.creator_id = creator_id
        self._events = logging.getLogger("events")

    async def execute(self, for_date: date) -> None:
        if await self.revisions_dao.get_published(for_date) is not None:
            return
        removed = 0
        for message in await self.sent_messages_dao.get_by_date(for_date):
            if message.chat_id == self.creator_id:
                continue
            await self.sender.delete_message(message.chat_id, message.message_id)
            await self.sent_messages_dao.remove(message.id)
            await self.uow.commit()
            removed += 1
            await asyncio.sleep(self.config.send_delay_seconds)
        if removed:
            self._events.info(
                "🙈 Расписание на %s скрыто: удалено сообщений %s",
                for_date.strftime("%d.%m.%Y"), removed,
            )
