from collections.abc import Sequence
from datetime import date
from typing import Protocol

from timetabler.application.models import BroadcastReport, ChannelPendingNotice, FeedbackNotice, NoticeButton, PublishReport, RevisionAnomalyReport
from timetabler.application.ports.schedule_sender import ChatDelivery
from timetabler.domain.revisions import Revision
from timetabler.domain.users import User


class CreatorNotifier(Protocol):
    async def ask_revision_approval(self, revision: Revision) -> None: ...

    async def notify_revision_report(self, report: PublishReport) -> None: ...

    async def notify_error(self, title: str, details: str = "") -> None: ...

    async def notify_creator(
        self,
        text: str,
        *,
        buttons: Sequence[Sequence[NoticeButton]] = (),
        reply_to_message_id: int | None = None,
    ) -> None: ...

    async def notify_new_user(self, user: User) -> None: ...

    async def notify_feedback(
        self, notice: FeedbackNotice, reply_to_message_id: int
    ) -> None: ...

    async def notify_channel_pending(self, notice: ChannelPendingNotice) -> None: ...

    async def notify_hidden_revision(self, for_date: date, marker: str) -> None: ...

    async def notify_channel_send_failed(self, chat_id: int) -> None: ...

    async def notify_broadcast_report(self, report: BroadcastReport) -> None: ...


class ScheduleAdminNotifier(Protocol):
    async def notify_anomaly_report(
        self, chat_id: int, report: RevisionAnomalyReport
    ) -> ChatDelivery: ...
