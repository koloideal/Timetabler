import asyncio

from aiogram import Bot

from timetabler.application.ports import (
    CreatorNotifier,
    MessageCopier,
    MessageMaintenanceSender,
    RevisionDocumentSender,
    ScheduleAdminNotifier,
    ScheduleSender,
)
from timetabler.application.ports.repositories import (
    GroupChatConfigurationRepository,
    GroupChatLifecycleRepository,
    GroupChatLookupRepository,
    RevisionReadRepository,
    RevisionWriteRepository,
    UserDeliveryAudienceRepository,
    UserIdentityRepository,
    UserLookupRepository,
    UserModerationRepository,
    UserPreferenceRepository,
    UserRosterRepository,
    UserSubscriptionRepository,
)
from timetabler.application.administration.feedback import FeedbackService
from timetabler.application.administration.logs import LogsService
from timetabler.application.recipients.user_moderation import UserModerationService
from timetabler.application.recipients.user_preferences import UserPreferenceService
from timetabler.application.recipients.user_registry import UserRegistry
from timetabler.application.recipients.user_subscriptions import UserSubscriptionService
from timetabler.application.scheduling.anomaly_reports import RevisionAnomalyReportService
from timetabler.application.scheduling.detection.service import DetectRevision
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.bootstrap.container import build_container
from timetabler.infrastructure.config.models import BotConfig, Config, GoogleConfig, PostgresConfig
from timetabler.infrastructure.parsing.grid_parser import GridScheduleParser


def test_composition_root_binds_sender_ports_and_leaf_adapters() -> None:
    async def run() -> None:
        config = Config(
            postgres=PostgresConfig("localhost", 5432, "user", "password", "db"),
            bot=BotConfig("123:test", 1),
            google=GoogleConfig("missing.json"),
        )
        bot = Bot("123:test")
        container = build_container(config, bot)
        try:
            for port in (
                ScheduleSender,
                MessageMaintenanceSender,
                RevisionDocumentSender,
                CreatorNotifier,
                ScheduleAdminNotifier,
                MessageCopier,
                GridScheduleParser,
            ):
                assert await container.get(port) is not None
            async with container() as request:
                assert await request.get(PublishRevision) is not None
                assert await request.get(DetectRevision) is not None
                assert await request.get(RevisionAnomalyReportService) is not None
                assert await request.get(LogsService) is not None
                assert await request.get(FeedbackService) is not None
                for service in (
                    UserRegistry,
                    UserSubscriptionService,
                    UserPreferenceService,
                    UserModerationService,
                ):
                    assert await request.get(service) is not None
                for port in (
                    RevisionReadRepository,
                    RevisionWriteRepository,
                    UserLookupRepository,
                    UserRosterRepository,
                    UserDeliveryAudienceRepository,
                    UserIdentityRepository,
                    UserSubscriptionRepository,
                    UserPreferenceRepository,
                    UserModerationRepository,
                    GroupChatLookupRepository,
                    GroupChatLifecycleRepository,
                    GroupChatConfigurationRepository,
                ):
                    assert await request.get(port) is not None
        finally:
            await container.close()
            await bot.session.close()

    asyncio.run(run())
