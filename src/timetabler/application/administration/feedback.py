from timetabler.application.ports.repositories import FeedbackLinkRepository


class FeedbackService:
    def __init__(self, feedback_links: FeedbackLinkRepository) -> None:
        self.feedback_links = feedback_links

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
