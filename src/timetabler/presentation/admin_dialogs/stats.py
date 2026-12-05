from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from aiogram_dialog import DialogManager
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.administration.stats import StatsService
from timetabler.application.config import AppConfig
from timetabler.application.ports.repositories import RevisionReadRepository
from timetabler.application.recipients.channel import ChannelService
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.user import UserService
from timetabler.domain.recipients import ChannelStatus, GroupChatStatus
from timetabler.presentation.messages.admin_stats import format_admin_stats


@inject
async def get_admin_main_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserService],
    group_chat_service: FromDishka[GroupChatService],
    channel_service: FromDishka[ChannelService],
    revision_service: FromDishka[RevisionReadRepository],
    stats_service: FromDishka[StatsService],
    app_config: FromDishka[AppConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    users = await user_service.list_users()
    chats = await group_chat_service.list_chats()
    channels = await channel_service.list_channels()
    stats = await stats_service.dashboard(datetime.now(ZoneInfo("UTC")))
    last_revision = await revision_service.get_latest_published()
    active_chats = sum(1 for c in chats if c.status == GroupChatStatus.ACTIVE)
    enabled_channels = sum(1 for c in channels if c.status == ChannelStatus.APPROVED)
    return {
        "total_users": len(users),
        "total_chats": len(chats),
        "stats": format_admin_stats(
            stats, active_chats, len(chats), enabled_channels, len(channels),
            last_revision, app_config.revisions.update_timezone,
            app_config.poller.heartbeat_alert_seconds,
            datetime.now(ZoneInfo("UTC")),
        ),
    }
