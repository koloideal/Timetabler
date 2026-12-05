import logging

from timetabler.application.exceptions import StorageError
from timetabler.application.mass_broadcast.state import BroadcastJob
from timetabler.application.models import ScheduledBroadcast
from timetabler.application.ports.scheduled_broadcast_store import ScheduledBroadcastStore


class ScheduledBroadcastRecovery:
    def __init__(self, store: ScheduledBroadcastStore) -> None:
        self.store = store
        self.rows_by_job: dict[int, int] = {}
        self._logger = logging.getLogger(__name__)

    async def persist(self, job: BroadcastJob) -> None:
        if job.scheduled_for is None or job.id in self.rows_by_job:
            return
        try:
            row_id = await self.store.create(
                label=job.label,
                src_chat_id=job.from_chat_id,
                src_message_ids=job.message_ids,
                run_at=job.scheduled_for,
                user_ids=job.users,
                chat_ids=job.chats,
            )
            self.rows_by_job[job.id] = row_id
        except StorageError:
            self._logger.exception("Cannot persist scheduled broadcast #%s", job.id)

    async def drop(self, job_id: int) -> None:
        row_id = self.rows_by_job.pop(job_id, None)
        if row_id is None:
            return
        try:
            await self.store.delete(row_id)
        except StorageError:
            self._logger.exception("Cannot delete scheduled broadcast row %s", row_id)

    def forget(self, job_id: int) -> None:
        self.rows_by_job.pop(job_id, None)

    def has_row(self, job_id: int) -> bool:
        return job_id in self.rows_by_job

    async def rows(self) -> list[ScheduledBroadcast]:
        try:
            return await self.store.list_all()
        except StorageError:
            self._logger.exception("Cannot restore scheduled broadcasts")
            return []
