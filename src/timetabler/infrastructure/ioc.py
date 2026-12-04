from collections.abc import AsyncIterable
from zoneinfo import ZoneInfo

from dishka import Provider, Scope, alias, provide, provide_all
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.application.administration.settings import SettingsService
from timetabler.application.administration.stats import StatsService
from timetabler.application.mass_broadcast.audience import AudienceService
from timetabler.application.mass_broadcast.service import MassBroadcastService
from timetabler.application.ports import (
    ChatMembershipProbe,
    CreatorNotifier,
    MassSender,
    ScheduleParser,
    ScheduleSender,
)
from timetabler.application.ports.repositories import (
    ChannelRepository,
    ChatMessageRepository,
    DeliveryRepository,
    GroupChatRepository,
    RevisionRepository,
    ScheduledBroadcastRepository,
    SentMessageRepository,
    SettingsRepository,
    SheetSourceRepository,
    StudyGroupRepository,
    UserAccountRepository,
    UserActivityRepository,
    UserDeliveryStateRepository,
    UserRepository,
)
from timetabler.application.ports.scheduled_broadcast_store import ScheduledBroadcastStore
from timetabler.application.ports.sheet_reader import SheetValuesReader, SheetWorkbookExporter
from timetabler.application.ports.unit_of_work import UnitOfWork
from timetabler.application.recipients.channel import ChannelService
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.manageable_chats import ManageableChatsService
from timetabler.application.recipients.study_group import StudyGroupService
from timetabler.application.recipients.user import UserService
from timetabler.application.recipients.user_directory import UserDirectory
from timetabler.application.scheduling.catalog import ScheduleCatalog
from timetabler.application.scheduling.detection.service import DetectRevision
from timetabler.application.scheduling.detection.snapshots import SheetSnapshotReader
from timetabler.application.scheduling.publishing.channel_delivery import ChannelDeliveryService
from timetabler.application.scheduling.publishing.deliver_group_chat import DeliverGroupChat
from timetabler.application.scheduling.publishing.direct_message_delivery import DirectMessageDeliveryService
from timetabler.application.scheduling.publishing.group_chat_delivery import GroupChatDeliveryService
from timetabler.application.scheduling.publishing.publish_revision import PublishRevision
from timetabler.application.scheduling.publishing.resend_day import ResendDay
from timetabler.application.scheduling.publishing.revision_delivery import RevisionDeliveryExecutor
from timetabler.application.scheduling.publishing.teacher_changes import TeacherChangeDetector
from timetabler.application.scheduling.publishing.withdraw_day import WithdrawDay
from timetabler.application.scheduling.publishing.xlsx_distribution import XlsxDistributionService
from timetabler.application.scheduling.revisions import RevisionService
from timetabler.application.scheduling.sheets import SheetsService
from timetabler.domain.timing import LessonTimingConfig, LessonTimingResolver
from timetabler.infrastructure.config.app import (
    AppConfig,
    MassBroadcastConfig,
    PollerConfig,
    RevisionsConfig,
    SheetsClientConfig,
    SheetsSettingsConfig,
)
from timetabler.infrastructure.config.models import Config
from timetabler.infrastructure.database.config import new_session_maker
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
from timetabler.infrastructure.parsing.grid_parser import GridScheduleParser
from timetabler.infrastructure.sheets import GoogleSheetsClient
from timetabler.presentation.telegram import (
    TelegramChatMembershipProbe,
    TelegramMassSender,
    TelegramNotifier,
    TelegramScheduleSender,
)


class DatabaseProvider(Provider):
    scope = Scope.REQUEST

    user_repository = alias(source=UsersDAO, provides=UserRepository)
    user_delivery_state_repository = alias(
        source=UsersDAO, provides=UserDeliveryStateRepository
    )
    user_activity_repository = alias(source=UsersDAO, provides=UserActivityRepository)
    user_account_repository = alias(source=UsersDAO, provides=UserAccountRepository)
    channel_repository = alias(source=ChannelsDAO, provides=ChannelRepository)
    group_chat_repository = alias(source=GroupChatsDAO, provides=GroupChatRepository)
    study_group_repository = alias(source=StudyGroupsDAO, provides=StudyGroupRepository)
    revision_repository = alias(source=RevisionsDAO, provides=RevisionRepository)
    sent_message_repository = alias(source=SentMessagesDAO, provides=SentMessageRepository)
    delivery_repository = alias(source=DeliveriesDAO, provides=DeliveryRepository)
    sheet_source_repository = alias(source=SheetSourcesDAO, provides=SheetSourceRepository)
    chat_message_repository = alias(source=ChatMessagesDAO, provides=ChatMessageRepository)
    settings_repository = alias(source=SettingsDAO, provides=SettingsRepository)
    scheduled_broadcast_repository = alias(
        source=ScheduledBroadcastsDAO, provides=ScheduledBroadcastRepository
    )
    unit_of_work = alias(source=AsyncSession, provides=UnitOfWork)

    daos = provide_all(
        UsersDAO,
        ChannelsDAO,
        GroupChatsDAO,
        StudyGroupsDAO,
        RevisionsDAO,
        SentMessagesDAO,
        DeliveriesDAO,
        SheetSourcesDAO,
        ChatMessagesDAO,
        SettingsDAO,
        KnownTeachersDAO,
        FeedbackLinksDAO,
        ScheduledBroadcastsDAO,
    )

    @provide(scope=Scope.APP)
    def get_session_maker(self, config: Config) -> async_sessionmaker[AsyncSession]:
        return new_session_maker(config.postgres.dsn)

    @provide(scope=Scope.APP)
    def get_scheduled_broadcast_store(
        self, session_maker: async_sessionmaker[AsyncSession]
    ) -> ScheduledBroadcastStore:
        return SqlScheduledBroadcastStore(session_maker)

    @provide
    async def get_session(
        self, session_maker: async_sessionmaker[AsyncSession]
    ) -> AsyncIterable[AsyncSession]:
        async with session_maker() as session:
            async with session.begin():
                yield session


class ServicesProvider(Provider):
    scope = Scope.REQUEST

    services = provide_all(
        UserService,
        UserDirectory,
        ChannelService,
        GroupChatService,
        ChatLogService,
        SheetsService,
        SettingsService,
        StatsService,
        AudienceService,
        RevisionService,
        LessonTimingResolver,
        SheetSnapshotReader,
        DetectRevision,
        ChannelDeliveryService,
        GroupChatDeliveryService,
        DirectMessageDeliveryService,
        TeacherChangeDetector,
        RevisionDeliveryExecutor,
        XlsxDistributionService,
        PublishRevision,
        ResendDay,
        DeliverGroupChat,
    )

    @provide
    def get_study_group_service(
        self, study_groups: StudyGroupRepository, app_config: AppConfig
    ) -> StudyGroupService:
        return StudyGroupService(study_groups, app_config.max_alias_length)

    @provide
    def get_schedule_catalog(
        self,
        revisions: RevisionRepository,
        study_groups: StudyGroupRepository,
        timing: LessonTimingResolver,
        revisions_config: RevisionsConfig,
        config: Config,
    ) -> ScheduleCatalog:
        return ScheduleCatalog(
            revisions,
            study_groups,
            timing,
            ZoneInfo(revisions_config.update_timezone),
            config.bot.creator_id,
        )

    @provide
    def get_withdraw_day(
        self,
        sender: ScheduleSender,
        uow: UnitOfWork,
        revisions: RevisionRepository,
        sent_messages: SentMessageRepository,
        revisions_config: RevisionsConfig,
        config: Config,
    ) -> WithdrawDay:
        return WithdrawDay(
            sender,
            uow,
            revisions,
            sent_messages,
            revisions_config,
            config.bot.creator_id,
        )


class SheetsProvider(Provider):
    scope = Scope.APP

    sheet_values_reader = alias(source=GoogleSheetsClient, provides=SheetValuesReader)
    workbook_exporter = alias(source=GoogleSheetsClient, provides=SheetWorkbookExporter)

    @provide
    def get_sheets_client(
        self, client_config: SheetsClientConfig, config: Config
    ) -> GoogleSheetsClient:
        return GoogleSheetsClient(client_config, config.google.credentials_path)


class ParsersProvider(Provider):
    scope = Scope.APP

    grid_parser = provide(GridScheduleParser)
    schedule_parser = alias(source=GridScheduleParser, provides=ScheduleParser)


class PresentationProvider(Provider):
    scope = Scope.APP

    telegram_notifier = provide(TelegramNotifier)
    creator_notifier = alias(source=TelegramNotifier, provides=CreatorNotifier)
    telegram_schedule_sender = provide(TelegramScheduleSender)
    schedule_sender = alias(source=TelegramScheduleSender, provides=ScheduleSender)
    telegram_mass_sender = provide(TelegramMassSender)
    mass_sender = alias(source=TelegramMassSender, provides=MassSender)
    telegram_membership_probe = provide(TelegramChatMembershipProbe)
    membership_probe = alias(
        source=TelegramChatMembershipProbe, provides=ChatMembershipProbe
    )

    @provide
    def get_manageable_chats_service(
        self, membership: ChatMembershipProbe
    ) -> ManageableChatsService:
        return ManageableChatsService(membership)

    @provide
    def get_mass_broadcast_service(
        self,
        sender: MassSender,
        notifier: CreatorNotifier,
        config: MassBroadcastConfig,
        store: ScheduledBroadcastStore,
    ) -> MassBroadcastService:
        return MassBroadcastService(sender, notifier, config, store)


class AppConfigProvider(Provider):
    scope = Scope.APP

    @provide
    def get_app_config(self) -> AppConfig:
        return AppConfig()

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
    def get_lesson_timing_config(self, app_config: AppConfig) -> LessonTimingConfig:
        return app_config.lesson_timing
