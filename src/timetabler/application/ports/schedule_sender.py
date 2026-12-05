from dataclasses import dataclass
from datetime import date
from typing import Protocol

from timetabler.application.models import RecipientNotice, RevisionXlsxDocument
from timetabler.domain.revisions import DiffLine
from timetabler.domain.schedule import DaySchedule
from timetabler.domain.users import SubgroupMode


@dataclass
class ChatDelivery:
    message_id: int | None = None
    migrate_to: int | None = None
    failed: bool = False
    forbidden: bool = False
    error: str | None = None


class ChannelScheduleSender(Protocol):
    async def send_channel_schedule(
        self, chat_id: int, for_date: date, day: DaySchedule
    ) -> int | None: ...

    async def delete_message(self, chat_id: int, message_id: int) -> None: ...


class DirectMessageScheduleSender(Protocol):
    async def send_group_schedule(
        self, chat_id: int, for_date: date, day: DaySchedule, group_id: int,
        mode: SubgroupMode = SubgroupMode.ALL, silent: bool = False,
        diff_lines: list[DiffLine] | None = None,
    ) -> ChatDelivery: ...

    async def send_teacher_schedule(
        self, chat_id: int, for_date: date, day: DaySchedule, teacher: str,
        silent: bool = False,
    ) -> ChatDelivery: ...

    async def delete_message(self, chat_id: int, message_id: int) -> None: ...


class GroupChatScheduleSender(Protocol):
    async def send_chat_schedule(
        self, chat_id: int, for_date: date, day: DaySchedule, group_id: int,
    ) -> ChatDelivery: ...

    async def delete_message(self, chat_id: int, message_id: int) -> None: ...

    async def pin_chat_message(self, chat_id: int, message_id: int) -> bool: ...

    async def unpin_chat_message(self, chat_id: int, message_id: int) -> None: ...

    async def send_recipient_notice(
        self, chat_id: int, notice: RecipientNotice
    ) -> bool: ...


class MessageMaintenanceSender(Protocol):
    async def delete_message(self, chat_id: int, message_id: int) -> None: ...


class RevisionDocumentSender(Protocol):
    async def send_revision_document(
        self, chat_id: int, document: RevisionXlsxDocument
    ) -> ChatDelivery: ...


class ScheduleSender(
    ChannelScheduleSender,
    DirectMessageScheduleSender,
    GroupChatScheduleSender,
    MessageMaintenanceSender,
    RevisionDocumentSender,
    Protocol,
):
    pass
