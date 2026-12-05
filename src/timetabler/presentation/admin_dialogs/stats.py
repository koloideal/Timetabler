from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from aiogram_dialog import DialogManager
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject

from timetabler.application.administration.stats import StatsService
from timetabler.application.config import PollerConfig, RevisionsConfig
from timetabler.application.ports.repositories import RevisionReadRepository, UserRosterRepository
from timetabler.application.recipients.channel import ChannelService
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.domain.recipients import ChannelStatus, GroupChatStatus
from timetabler.presentation.messages.admin_stats import format_admin_stats


@inject
async def get_admin_main_data(
    dialog_manager: DialogManager,
    user_service: FromDishka[UserRosterRepository],
    group_chat_service: FromDishka[GroupChatService],
    channel_service: FromDishka[ChannelService],
    revision_service: FromDishka[RevisionReadRepository],
    stats_service: FromDishka[StatsService],
    poller_config: FromDishka[PollerConfig],
    revisions_config: FromDishka[RevisionsConfig],
    **kwargs: Any,
) -> dict[str, Any]:
    users = await user_service.get_all()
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
            last_revision, revisions_config.update_timezone,
            poller_config.heartbeat_alert_seconds,
            datetime.now(ZoneInfo("UTC")),
        ),
    }
