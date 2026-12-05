import asyncio
import logging
from datetime import UTC, datetime

from timetabler.application.config import MassBroadcastConfig
from timetabler.application.exceptions import NotificationError
from timetabler.application.mass_broadcast.audience import Audience
from timetabler.application.mass_broadcast.recovery import ScheduledBroadcastRecovery
from timetabler.application.mass_broadcast.runner import BroadcastRunner
from timetabler.application.mass_broadcast.state import BroadcastJob, BroadcastJobRegistry
from timetabler.application.ports import CreatorNotifier, MassSender
from timetabler.application.ports.scheduled_broadcast_store import ScheduledBroadcastStore


class MassBroadcastService:
    def __init__(
        self,
        sender: MassSender,
        notifier: CreatorNotifier,
        config: MassBroadcastConfig,
        store: ScheduledBroadcastStore,
    ) -> None:
        self.registry = BroadcastJobRegistry()
        self.recovery = ScheduledBroadcastRecovery(store)
        self.runner = BroadcastRunner(sender, notifier, config)
        self.notifier = notifier
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")

    def active(self) -> BroadcastJob | None:
        return self.registry.active()

    def scheduled(self) -> BroadcastJob | None:
        return self.registry.scheduled()

    def latest(self) -> BroadcastJob | None:
        return self.registry.latest()

    def get(self, job_id: int) -> BroadcastJob | None:
        return self.registry.get(job_id)

    def start(
        self, audience: Audience, from_chat_id: int, message_ids: list[int], label: str
    ) -> BroadcastJob:
        if self.active() is not None:
            raise RuntimeError("Another broadcast is already running")
        job = self.registry.create(
            label=label,
            from_chat_id=from_chat_id,
            message_ids=message_ids,
            users=list(dict.fromkeys(audience.user_ids)),
            chats=list(dict.fromkeys(audience.chat_ids)),
            sending=True,
        )
        job.task = asyncio.create_task(self.runner.run(job))
        return job

    def schedule(
        self,
        audience: Audience,
        from_chat_id: int,
        message_ids: list[int],
        label: str,
        run_at: datetime,
    ) -> BroadcastJob:
        if self.active() is not None or self.scheduled() is not None:
            raise RuntimeError("Another broadcast is already running")
        job = self.registry.create(
            label=label,
            from_chat_id=from_chat_id,
            message_ids=message_ids,
            users=list(dict.fromkeys(audience.user_ids)),
            chats=list(dict.fromkeys(audience.chat_ids)),
            scheduled_for=run_at,
        )
        job.task = asyncio.create_task(self._run_scheduled(job))
        return job

    async def restore(self) -> None:
        for row in await self.recovery.rows():
            if self.active() is not None or self.scheduled() is not None:
                self._events.warning(
                    "⚠️ Пропускаю восстановленную рассылку — уже есть другая"
                )
                break
            job = self.registry.create(
                label=row.label,
                from_chat_id=row.src_chat_id,
                message_ids=list(row.src_message_ids),
                users=list(row.user_ids),
                chats=list(row.chat_ids),
                scheduled_for=row.run_at,
            )
            self.recovery.rows_by_job[job.id] = row.id
            job.task = asyncio.create_task(self._run_scheduled(job))
            self._events.info(
                "🕐 Восстановлена рассылка #%s (была запланирована на %s)",
                job.id, row.run_at.strftime("%d.%m %H:%M"),
            )

    async def _run_scheduled(self, job: BroadcastJob) -> None:
        if job.scheduled_for is None:
            return
        await self.recovery.persist(job)
        if job.cancelled:
            job.finished_at = datetime.now(UTC)
            await self.recovery.drop(job.id)
            return
        delay = (job.scheduled_for - datetime.now(UTC)).total_seconds()
        self._events.info(
            "🕐 Рассылка #%s запланирована на %s: %s — юзеров %s, чатов %s",
            job.id, job.scheduled_for.strftime("%d.%m %H:%M"), job.label,
            len(job.users), len(job.chats),
        )
        if delay > 0:
            await asyncio.sleep(delay)
        if job.cancelled:
            job.finished_at = datetime.now(UTC)
            await self.recovery.drop(job.id)
            return
        busy = self.active()
        if busy is not None and busy is not job:
            job.cancelled = True
            job.finished_at = datetime.now(UTC)
            await self.recovery.drop(job.id)
            try:
                await self.notifier.notify_creator(
                    f"⛔ Запланированная рассылка #{job.id} отменена — "
                    f"в момент старта шла рассылка #{busy.id}"
                )
            except NotificationError:
                self._logger.exception("Cannot notify about cancelled scheduled broadcast")
            return
        await self.recovery.drop(job.id)
        await self.runner.run(job)

    def cancel(self, job_id: int) -> bool:
        job = self.registry.get(job_id)
        if job is None or not job.running:
            return False
        job.cancelled = True
        if not job.sending:
            job.finished_at = datetime.now(UTC)
            if job.task is not None:
                job.task.cancel()
        if self.recovery.has_row(job_id):
            try:
                asyncio.get_running_loop().create_task(self.recovery.drop(job_id))
            except RuntimeError:
                self.recovery.forget(job_id)
        return True
