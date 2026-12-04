import logging

from aiogram import F, Router
from aiogram.enums import ChatMemberStatus
from aiogram.enums.chat_type import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ChatMemberUpdated
from dishka import FromDishka

from timetabler.application.recipients.channel import ChannelService
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.user import UserService
from timetabler.domain.recipients import GroupChatStatus
from timetabler.presentation.messages import channel_approval_markup, group_setup_markup
from timetabler.presentation.telegram import TelegramNotifier


def new_group_router() -> Router:
    router = Router()
    router.message.filter(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
    logger = logging.getLogger(__name__)

    @router.my_chat_member()
    async def on_bot_membership_change(
        event: ChatMemberUpdated,
        group_chat_service: FromDishka[GroupChatService],
        channel_service: FromDishka[ChannelService],
        user_service: FromDishka[UserService],
        notifier: FromDishka[TelegramNotifier],
    ) -> None:
        status = event.new_chat_member.status

        if event.chat.type == ChatType.CHANNEL:
            if status == ChatMemberStatus.ADMINISTRATOR:
                await channel_service.register_pending(event.chat.id, event.chat.title)
                logger.info("Bot added to channel %s (%s)", event.chat.id, event.chat.title)
                title = event.chat.title or str(event.chat.id)
                byline = (
                    f"\n<b>Добавил:</b> @{event.from_user.username}"
                    if event.from_user and event.from_user.username
                    else ""
                )
                await notifier.notify_creator(
                    f"<b>📢 Новый канал</b>\n\n"
                    f"<b>Название:</b> {title}\n"
                    f"<b>ID:</b> <code>{event.chat.id}</code>{byline}\n\n"
                    "Одобрить?",
                    reply_markup=channel_approval_markup(event.chat.id),
                )
            elif status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
                await channel_service.remove(event.chat.id)
                logger.info("Bot removed from channel %s", event.chat.id)
            return

        if event.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            return

        if status in (ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR):
            if event.bot is not None:
                try:
                    full = await event.bot.get_chat(event.chat.id)
                except TelegramAPIError:
                    full = None
                if full is not None and full.linked_chat_id is not None:
                    await group_chat_service.remove(event.chat.id)
                    logger.info(
                        "Skipped linked discussion group %s (%s)",
                        event.chat.id, event.chat.title,
                    )
                    return

            added_by = event.from_user.id if event.from_user else None
            chat = await group_chat_service.register(event.chat.id, event.chat.title, added_by)
            logger.info("Bot added to chat %s (%s)", event.chat.id, event.chat.title)

            if chat is not None and chat.status == GroupChatStatus.NOT_CONFIGURED and event.bot is not None:
                title = event.chat.title or str(event.chat.id)
                invited = False
                if (
                    event.from_user is not None
                    and await user_service.get_by_id(event.from_user.id) is not None
                ):
                    try:
                        await event.bot.send_message(
                            event.from_user.id,
                            f"👋 Вы добавили меня в «{title}».\n\nНастроить расписание сейчас?",
                            reply_markup=group_setup_markup(event.chat.id),
                        )
                        invited = True
                    except TelegramAPIError:
                        pass
                if not invited:
                    me = await event.bot.get_me()
                    try:
                        await event.bot.send_message(
                            event.chat.id,
                            f"👋 Админ группы, откройте @{me.username} и нажмите "
                            "«💬 Мои чаты», чтобы настроить расписание.",
                        )
                    except TelegramAPIError:
                        pass
        elif status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
            await group_chat_service.mark_removed(event.chat.id)
            logger.info("Bot removed from chat %s", event.chat.id)

    return router
