from collections.abc import AsyncIterable

from aiogram import Bot
from dishka import Provider, Scope, provide
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.application.administration.settings import SettingsService
from timetabler.application.administration.stats import StatsService
from timetabler.application.mass_broadcast.audience import AudienceService
from timetabler.application.mass_broadcast.service import MassBroadcastService
from timetabler.application.ports import CreatorNotifier, MassSender, ScheduleParser, ScheduleSender
from timetabler.application.recipients.channel import ChannelService
from timetabler.application.recipients.group_chat import GroupChatService
from timetabler.application.recipients.manageable_chats import ManageableChatsService
from timetabler.application.recipients.study_group import StudyGroupService
from timetabler.application.recipients.user import UserService
from timetabler.application.scheduling.detection.service import DetectRevision
from timetabler.application.scheduling.detection.snapshots import SheetSnapshotReader
from timetabler.application.scheduling.publishing.broadcast import BroadcastService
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
from timetabler.infrastructure.parsing.grid_parser import GridScheduleParser
from timetabler.infrastructure.sheets import GoogleSheetsClient
from timetabler.presentation.telegram import TelegramMassSender, TelegramNotifier, TelegramScheduleSender


class DatabaseProvider(Provider):
    scope = Scope.REQUEST

    @provide(scope=Scope.APP)
    def get_session_maker(self, config: Config) -> async_sessionmaker[AsyncSession]:
        return new_session_maker(config.postgres.dsn)

    @provide
    async def get_session(
        self, session_maker: async_sessionmaker[AsyncSession]
    ) -> AsyncIterable[AsyncSession]:
        async with session_maker() as session:
            async with session.begin():
                yield session

    @provide
    def get_users_dao(self, session: AsyncSession) -> UsersDAO:
        return UsersDAO(session)

    @provide
    def get_channels_dao(self, session: AsyncSession) -> ChannelsDAO:
        return ChannelsDAO(session)

    @provide
    def get_group_chats_dao(self, session: AsyncSession) -> GroupChatsDAO:
        return GroupChatsDAO(session)

    @provide
    def get_study_groups_dao(self, session: AsyncSession) -> StudyGroupsDAO:
        return StudyGroupsDAO(session)

    @provide
    def get_revisions_dao(
        self, session: AsyncSession, known_teachers_dao: KnownTeachersDAO
    ) -> RevisionsDAO:
        return RevisionsDAO(session, known_teachers_dao)

    @provide
    def get_sent_messages_dao(self, session: AsyncSession) -> SentMessagesDAO:
        return SentMessagesDAO(session)

    @provide
    def get_deliveries_dao(self, session: AsyncSession) -> DeliveriesDAO:
        return DeliveriesDAO(session)

    @provide
    def get_sheet_sources_dao(self, session: AsyncSession) -> SheetSourcesDAO:
        return SheetSourcesDAO(session)

    @provide
    def get_chat_messages_dao(self, session: AsyncSession) -> ChatMessagesDAO:
        return ChatMessagesDAO(session)

    @provide
    def get_settings_dao(self, session: AsyncSession) -> SettingsDAO:
        return SettingsDAO(session)

    @provide
    def get_known_teachers_dao(self, session: AsyncSession) -> KnownTeachersDAO:
        return KnownTeachersDAO(session)

    @provide
    def get_feedback_links_dao(self, session: AsyncSession) -> FeedbackLinksDAO:
        return FeedbackLinksDAO(session)

    @provide
    def get_scheduled_broadcasts_dao(
        self, session: AsyncSession
    ) -> ScheduledBroadcastsDAO:
        return ScheduledBroadcastsDAO(session)


class ServicesProvider(Provider):
    scope = Scope.REQUEST

    @provide
    def get_user_service(self, users_dao: UsersDAO) -> UserService:
        return UserService(users_dao)

    @provide
    def get_channel_service(self, channels_dao: ChannelsDAO) -> ChannelService:
        return ChannelService(channels_dao)

    @provide
    def get_group_chat_service(self, group_chats_dao: GroupChatsDAO) -> GroupChatService:
        return GroupChatService(group_chats_dao)

    @provide
    def get_chat_log_service(self, chat_messages_dao: ChatMessagesDAO) -> ChatLogService:
        return ChatLogService(chat_messages_dao)

    @provide
    def get_study_group_service(self, study_groups_dao: StudyGroupsDAO) -> StudyGroupService:
        return StudyGroupService(study_groups_dao)

    @provide
    def get_sheets_service(
        self, sheet_sources_dao: SheetSourcesDAO, sheets_client: GoogleSheetsClient
    ) -> SheetsService:
        return SheetsService(sheet_sources_dao, sheets_client)

    @provide
    def get_settings_service(
        self,
        settings_dao: SettingsDAO,
        settings_config: SheetsSettingsConfig,
    ) -> SettingsService:
        return SettingsService(settings_dao, settings_config)

    @provide
    def get_stats_service(
        self,
        users_dao: UsersDAO,
        deliveries_dao: DeliveriesDAO,
        revisions_dao: RevisionsDAO,
        settings_dao: SettingsDAO,
        poller_config: PollerConfig,
    ) -> StatsService:
        return StatsService(
            users_dao, deliveries_dao, revisions_dao, settings_dao, poller_config
        )

    @provide
    def get_audience_service(
        self,
        users_dao: UsersDAO,
        group_chats_dao: GroupChatsDAO,
        study_groups_dao: StudyGroupsDAO,
    ) -> AudienceService:
        return AudienceService(users_dao, group_chats_dao, study_groups_dao)

    @provide
    def get_revision_service(
        self,
        revisions_dao: RevisionsDAO,
        study_groups_dao: StudyGroupsDAO,
    ) -> RevisionService:
        return RevisionService(revisions_dao, study_groups_dao)

    @provide
    def get_broadcast_service(
        self,
        sender: ScheduleSender,
        session: AsyncSession,
        session_maker: async_sessionmaker[AsyncSession],
        users_dao: UsersDAO,
        group_chats_dao: GroupChatsDAO,
        channels_dao: ChannelsDAO,
        study_groups_dao: StudyGroupsDAO,
        revisions_dao: RevisionsDAO,
        sent_messages_dao: SentMessagesDAO,
        deliveries_dao: DeliveriesDAO,
        notifier: CreatorNotifier,
        revisions_config: RevisionsConfig,
        timing: LessonTimingResolver,
        config: Config,
        sheets_client: GoogleSheetsClient,
        sheets_service: SheetsService,
    ) -> BroadcastService:
        return BroadcastService(
            sender, session, session_maker, users_dao, group_chats_dao, channels_dao,
            study_groups_dao, revisions_dao, sent_messages_dao, deliveries_dao,
            notifier, revisions_config, timing, config.bot.creator_id,
            sheets_client, sheets_service,
        )

    @provide
    def get_lesson_timing_resolver(
        self, config: LessonTimingConfig
    ) -> LessonTimingResolver:
        return LessonTimingResolver(config)

    @provide
    def get_detection_service(
        self,
        sheets_client: GoogleSheetsClient,
        parser: ScheduleParser,
        settings_service: SettingsService,
        sheets_service: SheetsService,
        revision_service: RevisionService,
        notifier: CreatorNotifier,
        app_config: AppConfig,
        timing: LessonTimingResolver,
    ) -> DetectRevision:
        return DetectRevision(
            SheetSnapshotReader(sheets_client), parser, settings_service,
            sheets_service, revision_service, notifier, app_config, timing,
        )


class SheetsProvider(Provider):
    scope = Scope.APP

    @provide
    def get_sheets_client(
        self, client_config: SheetsClientConfig, config: Config
    ) -> GoogleSheetsClient:
        return GoogleSheetsClient(client_config, config.google.credentials_path)


class ParsersProvider(Provider):
    scope = Scope.APP

    @provide
    def get_schedule_parser(self, app_config: AppConfig) -> ScheduleParser:
        return GridScheduleParser(app_config)


class PresentationProvider(Provider):
    scope = Scope.APP

    @provide
    def get_telegram_notifier(
        self, bot: Bot, config: Config, app_config: AppConfig
    ) -> TelegramNotifier:
        return TelegramNotifier(bot, config, app_config)

    @provide
    def get_creator_notifier(self, notifier: TelegramNotifier) -> CreatorNotifier:
        return notifier

    @provide
    def get_telegram_schedule_sender(
        self, bot: Bot, app_config: AppConfig
    ) -> TelegramScheduleSender:
        return TelegramScheduleSender(bot, app_config)

    @provide
    def get_schedule_sender(self, sender: TelegramScheduleSender) -> ScheduleSender:
        return sender

    @provide
    def get_mass_sender(self, bot: Bot, config: MassBroadcastConfig) -> MassSender:
        return TelegramMassSender(bot, config)

    @provide
    def get_manageable_chats_service(self, bot: Bot) -> ManageableChatsService:
        return ManageableChatsService(bot)

    @provide
    def get_mass_broadcast_service(
        self,
        sender: MassSender,
        notifier: CreatorNotifier,
        config: MassBroadcastConfig,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> MassBroadcastService:
        return MassBroadcastService(sender, notifier, config, session_maker)


class AppConfigProvider(Provider):
    @provide(scope=Scope.APP)
    def get_app_config(self) -> AppConfig:
        return AppConfig()

    @provide(scope=Scope.APP)
    def get_sheets_client_config(self, app_config: AppConfig) -> SheetsClientConfig:
        return app_config.sheets_client

    @provide(scope=Scope.APP)
    def get_sheets_settings_config(self, app_config: AppConfig) -> SheetsSettingsConfig:
        return app_config.sheets_settings

    @provide(scope=Scope.APP)
    def get_revisions_config(self, app_config: AppConfig) -> RevisionsConfig:
        return app_config.revisions

    @provide(scope=Scope.APP)
    def get_poller_config(self, app_config: AppConfig) -> PollerConfig:
        return app_config.poller

    @provide(scope=Scope.APP)
    def get_mass_broadcast_config(self, app_config: AppConfig) -> MassBroadcastConfig:
        return app_config.mass_broadcast

    @provide(scope=Scope.APP)
    def get_lesson_timing_config(self, app_config: AppConfig) -> LessonTimingConfig:
        return app_config.lesson_timing
