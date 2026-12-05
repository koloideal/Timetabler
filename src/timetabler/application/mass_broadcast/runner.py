import asyncio
import logging
from datetime import UTC, datetime

from timetabler.application.config import MassBroadcastConfig
from timetabler.application.exceptions import NotificationError
from timetabler.application.mass_broadcast.state import BroadcastJob
from timetabler.application.models import BroadcastReport
from timetabler.application.ports import CreatorNotifier, MassSender
from timetabler.application.ports.mass_sender import CopyResult


class BroadcastRunner:
    def __init__(
        self,
        sender: MassSender,
        notifier: CreatorNotifier,
        config: MassBroadcastConfig,
    ) -> None:
        self.sender = sender
        self.notifier = notifier
        self.config = config
        self._logger = logging.getLogger(__name__)
        self._events = logging.getLogger("events")

    async def run(self, job: BroadcastJob) -> None:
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
                if result == CopyResult.OK:
                    job.sent += 1
                elif result == CopyResult.BLOCKED:
                    job.blocked += 1
                else:
                    job.failed += 1
                await asyncio.sleep(self.config.send_interval_seconds)
        except NotificationError:
            self._logger.exception("Mass broadcast #%s failed on Telegram API", job.id)
        except Exception:
            self._logger.exception("Mass broadcast #%s crashed", job.id)
        finally:
            job.finished_at = datetime.now(UTC)
        await self.report(job)

    async def report(self, job: BroadcastJob) -> None:
        finished = job.finished_at or datetime.now(UTC)
        seconds = (finished - job.started_at).total_seconds()
        skipped = job.total - job.done
        head = "⛔ Рассылка остановлена" if job.cancelled else "📣 Рассылка завершена"
        self._events.info(
            "%s #%s: отправлено %s, заблокировали бота %s, ошибок %s, не дошла очередь %s за %.0f с",
            head, job.id, job.sent, job.blocked, job.failed, skipped, seconds,
        )
        report = BroadcastReport(
            job_id=job.id,
            audience_label=job.label,
            sent=job.sent,
            total=job.total,
            blocked=job.blocked,
            failed=job.failed,
            skipped=skipped,
            seconds=seconds,
            cancelled=job.cancelled,
        )
        try:
            await self.notifier.notify_broadcast_report(report)
        except NotificationError:
            self._logger.exception("Cannot send mass broadcast report")
