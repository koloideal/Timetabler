from timetabler.application.config import CreatorConfig
from timetabler.application.exceptions import NotificationError
from timetabler.application.models import FeedbackNotice, FeedbackReplyResult, FeedbackReplyStatus
from timetabler.application.ports import CreatorNotifier, MessageCopier
from timetabler.application.ports.repositories import FeedbackLinkRepository, UserLookupRepository


class FeedbackService:
    def __init__(
        self,
        feedback_links: FeedbackLinkRepository,
        users: UserLookupRepository,
        copier: MessageCopier,
        notifier: CreatorNotifier,
        creator_config: CreatorConfig,
    ) -> None:
        self.feedback_links = feedback_links
        self.users = users
        self.copier = copier
        self.notifier = notifier
        self.creator_id = creator_config.creator_id

    async def submit(
        self, sender_id: int, username: str | None, chat_id: int, message_id: int
    ) -> bool:
        outcome = await self.copier.copy_message(chat_id, message_id, self.creator_id)
        copy_id = outcome.message_id
        if copy_id is None:
            return False
        await self.feedback_links.add(copy_id, sender_id, message_id)
        user = await self.users.get_by_id(sender_id)
        notice = FeedbackNotice(
            user_id=sender_id,
            username=username,
            role=user.role if user else None,
            groups=tuple(user.groups) if user else (),
            teachers=tuple(user.teachers) if user else (),
        )
        try:
            await self.notifier.notify_feedback(notice, reply_to_message_id=copy_id)
        except NotificationError:
            return False
        return True

    async def reply(
        self,
        copy_message_id: int,
        nested_copy_message_id: int | None,
        fallback_user_id: int | None,
        from_chat_id: int,
        message_id: int,
    ) -> FeedbackReplyResult:
        link = await self.find_linked_target(copy_message_id, nested_copy_message_id)
        if link is not None:
            target, original_id = link
        elif fallback_user_id is not None:
            target, original_id = fallback_user_id, None
        else:
            return FeedbackReplyResult(status=FeedbackReplyStatus.NO_TARGET)
        outcome = await self.copier.copy_message(
            from_chat_id, message_id, target, reply_to_message_id=original_id
        )
        if outcome.message_id is None:
            return FeedbackReplyResult(status=FeedbackReplyStatus.FAILED, error=outcome.error)
        return FeedbackReplyResult(status=FeedbackReplyStatus.SENT)

    async def record_copy(
        self, copy_message_id: int, user_id: int, original_message_id: int
    ) -> None:
        await self.feedback_links.add(copy_message_id, user_id, original_message_id)

    async def find_linked_target(
        self, copy_message_id: int, nested_copy_message_id: int | None = None
    ) -> tuple[int, int] | None:
        link = await self.feedback_links.get(copy_message_id)
        if link is None and nested_copy_message_id is not None:
            link = await self.feedback_links.get(nested_copy_message_id)
        return link
