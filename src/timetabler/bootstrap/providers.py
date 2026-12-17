import logging
from pathlib import Path
from collections.abc import AsyncIterable
from zoneinfo import ZoneInfo

from dishka import Provider, Scope, WithParents, provide, provide_all
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.application.administration.logs import LogsService
from timetabler.application.administration.delivery_errors import DeliveryErrorsService
from timetabler.application.administration.feedback import FeedbackService
from timetabler.application.administration.record_chat_message import RecordGroupChatMessage
from timetabler.application.administration.settings import SettingsService
from timetabler.application.administration.stats import StatsService
from timetabler.application.config import (
    AppConfig,
    CreatorConfig,
    DetectionConfig,
    GridParserConfig,
    LogsConfig,
    MassBroadcastConfig,
    PollerConfig,
    RevisionsConfig,
    SheetsClientConfig,
    SheetsSettingsConfig,
)
from timetabler.application.exceptions import StorageError
from timetabler.application.mass_broadcast.audience import AudienceService
from timetabler.application.mass_broadcast.service import MassBroadcastService
from timetabler.application.ports import (
    ScheduleSender,
)
from timetabler.application.ports.repositories import (
    RevisionReadRepository,
    SentMessageRepository,
    StudyGroupRepository,
    StudyGroupUsageRepository,
)
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.recipients.channel import ChannelService
from timetabler.application.recipients.check_user_access import CheckUserAccess
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.manageable_chats import ManageableChatsService
from timetabler.application.recipients.prune_dead_chats import PruneDeadChats
from timetabler.application.recipients.study_group import StudyGroupService
from timetabler.application.recipients.track_user_activity import TrackUserActivity
from timetabler.application.recipients.user_directory import UserDirectory
from timetabler.application.recipients.user_moderation import UserModerationService
from timetabler.application.recipients.user_preferences import UserPreferenceService
from timetabler.application.recipients.user_registry import UserRegistry
from timetabler.application.recipients.user_subscriptions import UserSubscriptionService
from timetabler.application.scheduling.anomaly_reports import RevisionAnomalyReportService
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.detection.service import DetectionState, DetectRevision
from timetabler.application.scheduling.detection.snapshots import SheetSnapshotReader
from timetabler.application.scheduling.poller import PollingState, SheetsPoller
from timetabler.application.scheduling.publishing.channel_delivery import ChannelDeliveryService
from timetabler.application.scheduling.publishing.deliver_group_chat import DeliverGroupChat
from timetabler.application.scheduling.publishing.direct_message_delivery import DirectMessageDeliveryService
from timetabler.application.scheduling.publishing.finalize_publication import FinalizePublication
from timetabler.application.scheduling.publishing.group_chat_delivery import GroupChatDeliveryService
from timetabler.application.scheduling.publishing.prepare_publication import PreparePublication
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.publishing.resend_day import ResendDay
from timetabler.application.scheduling.publishing.revision_delivery import RevisionDeliveryExecutor
from timetabler.application.scheduling.publishing.teacher_changes import TeacherChangeDetector
from timetabler.application.scheduling.publishing.withdraw_day import WithdrawDay
from timetabler.application.scheduling.publishing.xlsx_distribution import XlsxDistributionService
from timetabler.application.scheduling.revisions import RevisionCatalog, RevisionWriteService
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.application.scheduling.teacher_directory import TeacherDirectory
from timetabler.application.scheduling.transitions import RevisionTransitions
from timetabler.domain.timing import LessonTimingConfig, LessonTimingResolver
from timetabler.infrastructure.config.models import Config
from timetabler.infrastructure.database.config import new_engine, new_session_maker
from timetabler.infrastructure.database.dao import (
    ChannelsDAO,
    ChatMessagesDAO,
    DeliveriesDAO,
    FeedbackLinksDAO,
    GroupChatsDAO,
    KnownTeachersDAO,
    RevisionsDAO,
    ScheduledBroadcastsDAO,
    SentMessagesDAO,
    SettingsDAO,
    SheetSourcesDAO,
    StudyGroupsDAO,
    UsersDAO,
)
from timetabler.infrastructure.database.scheduled_broadcast_store import SqlScheduledBroadcastStore
from timetabler.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from timetabler.infrastructure.hashing import OrjsonContentHasher
from timetabler.infrastructure.parsing.grid_parser import GridScheduleParser
from timetabler.infrastructure.sheets import GoogleSheetsClient
from timetabler.presentation.messages.config import MessagesConfig
from timetabler.presentation.telegram.channel_greeter import TelegramChannelGreeter
from timetabler.presentation.telegram import (
    TelegramChatInspector,
    TelegramChatMembershipProbe,
    TelegramMassSender,
    TelegramNotifier,
    TelegramScheduleSender,
)


class DatabaseProvider(Provider):
    scope = Scope.REQUEST

    users = provide(UsersDAO, provides=WithParents[UsersDAO])
    channels = provide(ChannelsDAO, provides=WithParents[ChannelsDAO])
    group_chats = provide(GroupChatsDAO, provides=WithParents[GroupChatsDAO])
    study_groups = provide(StudyGroupsDAO, provides=WithParents[StudyGroupsDAO])
    revisions = provide(RevisionsDAO, provides=WithParents[RevisionsDAO])
    sent_messages = provide(SentMessagesDAO, provides=WithParents[SentMessagesDAO])
    deliveries = provide(DeliveriesDAO, provides=WithParents[DeliveriesDAO])
    sheet_sources = provide(SheetSourcesDAO, provides=WithParents[SheetSourcesDAO])
    content_hasher = provide(OrjsonContentHasher, provides=WithParents[OrjsonContentHasher], scope=Scope.APP)
    chat_messages = provide(ChatMessagesDAO, provides=WithParents[ChatMessagesDAO])
    settings = provide(SettingsDAO, provides=WithParents[SettingsDAO])
    scheduled_broadcasts = provide(
        ScheduledBroadcastsDAO, provides=WithParents[ScheduledBroadcastsDAO]
    )
    unit_of_work = provide(
        SqlAlchemyUnitOfWork, provides=WithParents[SqlAlchemyUnitOfWork]
    )
    known_teachers = provide(KnownTeachersDAO, provides=WithParents[KnownTeachersDAO])
    feedback_links = provide(FeedbackLinksDAO, provides=WithParents[FeedbackLinksDAO])

    scheduled_broadcast_store = provide(
        SqlScheduledBroadcastStore,
        provides=WithParents[SqlScheduledBroadcastStore],
        scope=Scope.APP,
    )

    @provide(scope=Scope.APP)
    async def get_engine(self, config: Config) -> AsyncIterable[AsyncEngine]:
        engine = new_engine(config.postgres.dsn)
        yield engine
        await engine.dispose()

    @provide(scope=Scope.APP)
    def get_session_maker(self, engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
        return new_session_maker(engine)

    @provide
    async def get_session(
        self, session_maker: async_sessionmaker[AsyncSession]
    ) -> AsyncIterable[AsyncSession]:
        logger = logging.getLogger(__name__)
        async with session_maker() as session:
            try:
                yield session
                try:
                    await session.commit()
                except DBAPIError as exc:
                    logger.exception("Request database commit failed")
                    raise StorageError("database commit failed") from exc
            except Exception:
                try:
                    await session.rollback()
                except DBAPIError:
                    logger.exception("Request database rollback failed")
                raise


class ServicesProvider(Provider):
    scope = Scope.REQUEST

    services = provide_all(
        UserRegistry,
        UserSubscriptionService,
        UserPreferenceService,
        UserModerationService,
        CheckUserAccess,
        TrackUserActivity,
        UserDirectory,
        ChannelService,
        GroupChatService,
        ManageableChatsService,
        PruneDeadChats,
        ChatLogService,
        DeliveryErrorsService,
        FeedbackService,
        RecordGroupChatMessage,
        SheetsService,
        SettingsService,
        StatsService,
        AudienceService,
        RevisionWriteService,
        RevisionTransitions,
        RevisionCatalog,
        LessonTimingResolver,
        SheetSnapshotReader,
        TeacherDirectory,
        RevisionAnomalyReportService,
        DetectRevision,
        SheetsPoller,
        ChannelDeliveryService,
        GroupChatDeliveryService,
        DirectMessageDeliveryService,
        TeacherChangeDetector,
        RevisionDeliveryExecutor,
        PreparePublication,
        FinalizePublication,
        XlsxDistributionService,
        PublishRevision,
        ResendDay,
        DeliverGroupChat,
    )
    mass_broadcast_service = provide(MassBroadcastService, scope=Scope.APP)
    polling_state = provide(PollingState, scope=Scope.APP)
    detection_state = provide(DetectionState, scope=Scope.APP)

    @provide
    def get_study_group_service(
        self,
        study_groups: StudyGroupRepository,
        usage: StudyGroupUsageRepository,
        app_config: AppConfig,
    ) -> StudyGroupService:
        return StudyGroupService(study_groups, usage, app_config.max_alias_length)

    @provide
    def get_schedule_catalog(
        self,
        revisions: RevisionReadRepository,
        study_groups: StudyGroupRepository,
        timing: LessonTimingResolver,
        revisions_config: RevisionsConfig,
        creator_config: CreatorConfig,
    ) -> ScheduleCatalog:
        return ScheduleCatalog(
            revisions,
            study_groups,
            timing,
            ZoneInfo(revisions_config.update_timezone),
            creator_config.creator_id,
        )

    @provide
    def get_withdraw_day(
        self,
        sender: ScheduleSender,
        uow: UnitOfWork,
        revisions: RevisionReadRepository,
        sent_messages: SentMessageRepository,
        revisions_config: RevisionsConfig,
        creator_config: CreatorConfig,
    ) -> WithdrawDay:
        return WithdrawDay(
            sender,
            uow,
            revisions,
            sent_messages,
            revisions_config,
            creator_config.creator_id,
        )


class SheetsProvider(Provider):
    scope = Scope.APP

    @provide
    def get_sheets_client(
        self, client_config: SheetsClientConfig, config: Config
    ) -> WithParents[GoogleSheetsClient]:
        return GoogleSheetsClient(client_config, config.google.credentials_path)


class ParsersProvider(Provider):
    scope = Scope.APP

    grid_parser = provide(GridScheduleParser, provides=WithParents[GridScheduleParser])


class PresentationProvider(Provider):
    scope = Scope.APP

    telegram_notifier = provide(TelegramNotifier, provides=WithParents[TelegramNotifier])
    channel_greeter = provide(TelegramChannelGreeter, provides=WithParents[TelegramChannelGreeter])
    telegram_schedule_sender = provide(
        TelegramScheduleSender, provides=WithParents[TelegramScheduleSender]
    )
    telegram_mass_sender = provide(
        TelegramMassSender, provides=WithParents[TelegramMassSender]
    )
    telegram_membership_probe = provide(
        TelegramChatMembershipProbe, provides=WithParents[TelegramChatMembershipProbe]
    )
    telegram_chat_inspector = provide(
        TelegramChatInspector, provides=WithParents[TelegramChatInspector]
    )


class AppConfigProvider(Provider):
    scope = Scope.APP

    @provide
    def get_app_config(self) -> AppConfig:
        return AppConfig()

    @provide
    def get_creator_config(self, config: Config) -> CreatorConfig:
        return CreatorConfig(config.bot.creator_id)

    @provide
    def get_grid_parser_config(self, app_config: AppConfig) -> GridParserConfig:
        return app_config.grid

    @provide
    def get_detection_config(self, app_config: AppConfig) -> DetectionConfig:
        return DetectionConfig(
            date_formats=app_config.date_formats,
            revisions=app_config.revisions,
            lesson_timing=app_config.lesson_timing,
        )

    @provide
    def get_sheets_client_config(self, app_config: AppConfig) -> SheetsClientConfig:
        return app_config.sheets_client

    @provide
    def get_sheets_settings_config(self, app_config: AppConfig) -> SheetsSettingsConfig:
        return app_config.sheets_settings

    @provide
    def get_revisions_config(self, app_config: AppConfig) -> RevisionsConfig:
        return app_config.revisions

    @provide
    def get_poller_config(self, app_config: AppConfig) -> PollerConfig:
        return app_config.poller

    @provide
    def get_mass_broadcast_config(self, app_config: AppConfig) -> MassBroadcastConfig:
        return app_config.mass_broadcast

    @provide
    def get_logs_config(self) -> LogsConfig:
        return LogsConfig()

    @provide
    def get_messages_config(self, revisions_config: RevisionsConfig) -> MessagesConfig:
        return MessagesConfig(update_timezone=revisions_config.update_timezone)

    @provide
    def get_logs_service(self) -> LogsService:
        return LogsService(Path("logs/logs.log"))

    @provide
    def get_lesson_timing_config(self, app_config: AppConfig) -> LessonTimingConfig:
        return app_config.lesson_timing
