import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from aiogram.exceptions import TelegramAPIError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.application.ports import CreatorNotifier, MassSender
from timetabler.application.ports.mass_sender import COPY_BLOCKED, COPY_OK
from timetabler.application.services.audience import Audience
from timetabler.infrastructure.config.app import MassBroadcastConfig
from timetabler.infrastructure.database.dao.scheduled_broadcasts_dao import (
    ScheduledBroadcastsDAO,
)


@dataclass
class BroadcastJob:
    id: int
    label: str
    from_chat_id: int
    message_ids: list[int]
    users: list[int]
    chats: list[int]
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    sent: int = 0
    blocked: int = 0
    failed: int = 0
    cancelled: bool = False
    task: asyncio.Task[None] | None = None
    scheduled_for: datetime | None = None
    sending: bool = False

    @property
    def total(self) -> int:
        return len(self.users) + len(self.chats)

    @property
    def done(self) -> int:
        return self.sent + self.blocked + self.failed

    @property
    def running(self) -> bool:
        return self.finished_at is None


class MassBroadcastService:
    def __init__(
        self,
        sender: MassSender,
        notifier: CreatorNotifier,
        config: MassBroadcastConfig,
        session_maker: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.sender = sender
        self.notifier = notifier
        self.config = config
        self._session_maker = session_maker
        self._jobs: dict[int, BroadcastJob] = {}
        self._persisted: dict[int, int] = {}
        self._counter = 0
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")

    def active(self) -> BroadcastJob | None:
        return next(
            (j for j in self._jobs.values() if j.running and j.sending), None
        )

    def scheduled(self) -> BroadcastJob | None:
        return next(
            (j for j in self._jobs.values() if j.running and not j.sending), None
        )

    def latest(self) -> BroadcastJob | None:
        return self._jobs[max(self._jobs)] if self._jobs else None

    def get(self, job_id: int) -> BroadcastJob | None:
        return self._jobs.get(job_id)

    def start(
        self, audience: Audience, from_chat_id: int, message_ids: list[int], label: str
    ) -> BroadcastJob:
        if self.active() is not None:
            raise RuntimeError("Another broadcast is already running")
        self._counter += 1
        job = BroadcastJob(
            id=self._counter,
            label=label,
            from_chat_id=from_chat_id,
            message_ids=message_ids,
            users=list(dict.fromkeys(audience.user_ids)),
            chats=list(dict.fromkeys(audience.chat_ids)),
            sending=True,
        )
        self._jobs[job.id] = job
        job.task = asyncio.create_task(self._run(job))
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
        self._counter += 1
        job = BroadcastJob(
            id=self._counter,
            label=label,
            from_chat_id=from_chat_id,
            message_ids=message_ids,
            users=list(dict.fromkeys(audience.user_ids)),
            chats=list(dict.fromkeys(audience.chat_ids)),
            scheduled_for=run_at,
        )
        self._jobs[job.id] = job
        job.task = asyncio.create_task(self._run_scheduled(job))
        return job

    async def _persist_row(self, job: BroadcastJob) -> None:
        if self._session_maker is None or job.scheduled_for is None:
            return
        try:
            async with self._session_maker() as session, session.begin():
                row_id = await ScheduledBroadcastsDAO(session).create(
                    label=job.label,
                    src_chat_id=job.from_chat_id,
                    src_message_ids=job.message_ids,
                    run_at=job.scheduled_for,
                    user_ids=job.users,
                    chat_ids=job.chats,
                )
            self._persisted[job.id] = row_id
        except SQLAlchemyError:
            self._logger.exception("Cannot persist scheduled broadcast #%s", job.id)

    async def _drop_row(self, job_id: int) -> None:
        row_id = self._persisted.pop(job_id, None)
        if row_id is None or self._session_maker is None:
            return
        try:
            async with self._session_maker() as session, session.begin():
                await ScheduledBroadcastsDAO(session).delete(row_id)
        except SQLAlchemyError:
            self._logger.exception("Cannot delete scheduled broadcast row %s", row_id)

    async def restore(self) -> None:
        """Поднимает запланированные рассылки из БД после рестарта."""
        if self._session_maker is None:
            return
        try:
            async with self._session_maker() as session:
                rows = await ScheduledBroadcastsDAO(session).list_all()
        except SQLAlchemyError:
            self._logger.exception("Cannot restore scheduled broadcasts")
            return
        for row in rows:
            if self.active() is not None or self.scheduled() is not None:
                self._events.warning(
                    "⚠️ Пропускаю восстановленную рассылку — уже есть другая"
                )
                break
            self._counter += 1
            job = BroadcastJob(
                id=self._counter,
                label=row.label,
                from_chat_id=row.src_chat_id,
                message_ids=list(row.src_message_ids),
                users=list(row.user_ids),
                chats=list(row.chat_ids),
                scheduled_for=row.run_at,
            )
            self._jobs[job.id] = job
            self._persisted[job.id] = row.id
            job.task = asyncio.create_task(self._run_scheduled(job))
            self._events.info(
                "🕐 Восстановлена рассылка #%s (была запланирована на %s)",
                job.id, row.run_at.strftime("%d.%m %H:%M"),
            )

    async def _run_scheduled(self, job: BroadcastJob) -> None:
        if job.scheduled_for is None:
            return
        if job.id not in self._persisted:
            await self._persist_row(job)
        if job.cancelled:
            job.finished_at = datetime.now(timezone.utc)
            await self._drop_row(job.id)
            return
        delay = (job.scheduled_for - datetime.now(timezone.utc)).total_seconds()
        self._events.info(
            "🕐 Рассылка #%s запланирована на %s: %s — юзеров %s, чатов %s",
            job.id, job.scheduled_for.strftime("%d.%m %H:%M"), job.label,
            len(job.users), len(job.chats),
        )
        if delay > 0:
            await asyncio.sleep(delay)
        if job.cancelled:
            job.finished_at = datetime.now(timezone.utc)
            await self._drop_row(job.id)
            return
        busy = self.active()
        if busy is not None and busy is not job:
            job.cancelled = True
            job.finished_at = datetime.now(timezone.utc)
            await self._drop_row(job.id)
            try:
                await self.notifier.notify_creator(
                    f"⛔ Запланированная рассылка #{job.id} отменена — "
                    f"в момент старта шла рассылка #{busy.id}"
                )
            except TelegramAPIError:
                self._logger.exception("Cannot notify about cancelled scheduled broadcast")
            return
        await self._drop_row(job.id)
        await self._run(job)

    def cancel(self, job_id: int) -> bool:
        job = self._jobs.get(job_id)
        if job is None or not job.running:
            return False
        job.cancelled = True
        if not job.sending:
            job.finished_at = datetime.now(timezone.utc)
            if job.task is not None:
                job.task.cancel()
        if job_id in self._persisted:
            try:
                asyncio.get_running_loop().create_task(self._drop_row(job_id))
            except RuntimeError:
                self._persisted.pop(job_id, None)
        return True

    async def _run(self, job: BroadcastJob) -> None:
        job.sending = True
        self._events.info(
            "📣 Рассылка #%s запущена: %s — юзеров %s, чатов %s",
            job.id, job.label, len(job.users), len(job.chats),
        )
        try:
            for chat_id in [*job.users, *job.chats]:
                if job.cancelled:
                    break
                result = await self.sender.copy_to(
                    chat_id, job.from_chat_id, job.message_ids
                )
                if result == COPY_OK:
                    job.sent += 1
                elif result == COPY_BLOCKED:
                    job.blocked += 1
                else:
                    job.failed += 1
                await asyncio.sleep(self.config.send_interval_seconds)
        except TelegramAPIError:
            self._logger.exception("Mass broadcast #%s failed on Telegram API", job.id)
        except Exception:
            self._logger.exception("Mass broadcast #%s crashed", job.id)
        finally:
            job.finished_at = datetime.now(timezone.utc)
        await self._report(job)

    async def _report(self, job: BroadcastJob) -> None:
        finished = job.finished_at or datetime.now(timezone.utc)
        seconds = (finished - job.started_at).total_seconds()
        skipped = job.total - job.done
        head = "⛔ Рассылка остановлена" if job.cancelled else "📣 Рассылка завершена"
        self._events.info(
            "%s #%s: отправлено %s, заблокировали бота %s, ошибок %s, не дошла очередь %s за %.0f с",
            head, job.id, job.sent, job.blocked, job.failed, skipped, seconds,
        )
        lines = [
            f"<b>{head}</b> · #{job.id}",
            f"<b>Аудитория:</b> {job.label}",
            f"✅ Доставлено: {job.sent} из {job.total}",
        ]
        if job.blocked:
            lines.append(f"🚫 Заблокировали бота / нет доступа: {job.blocked}")
        if job.failed:
            lines.append(f"❌ Ошибки: {job.failed}")
        if skipped:
            lines.append(f"⏭ Не отправлено (остановлена): {skipped}")
        lines.append(f"⏱ Время: {seconds:.0f} с")
        try:
            await self.notifier.notify_creator("\n".join(lines))
        except TelegramAPIError:
            self._logger.exception("Cannot send mass broadcast report")
