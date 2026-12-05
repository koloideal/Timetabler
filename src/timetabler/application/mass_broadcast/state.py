import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass
class BroadcastJob:
    id: int
    label: str
    from_chat_id: int
    message_ids: list[int]
    users: list[int]
    chats: list[int]
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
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


class BroadcastJobRegistry:
    def __init__(self) -> None:
        self.jobs: dict[int, BroadcastJob] = {}
        self.counter = 0

    def active(self) -> BroadcastJob | None:
        return next(
            (job for job in self.jobs.values() if job.running and job.sending), None
        )

    def scheduled(self) -> BroadcastJob | None:
        return next(
            (job for job in self.jobs.values() if job.running and not job.sending), None
        )

    def latest(self) -> BroadcastJob | None:
        return self.jobs[max(self.jobs)] if self.jobs else None

    def get(self, job_id: int) -> BroadcastJob | None:
        return self.jobs.get(job_id)

    def create(
        self,
        *,
        label: str,
        from_chat_id: int,
        message_ids: list[int],
        users: list[int],
        chats: list[int],
        sending: bool = False,
        scheduled_for: datetime | None = None,
    ) -> BroadcastJob:
        self.counter += 1
        job = BroadcastJob(
            id=self.counter,
            label=label,
            from_chat_id=from_chat_id,
            message_ids=message_ids,
            users=users,
            chats=chats,
            sending=sending,
            scheduled_for=scheduled_for,
        )
        self.jobs[job.id] = job
        return job
