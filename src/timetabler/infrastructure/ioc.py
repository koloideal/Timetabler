from collections.abc import AsyncIterable

from aiogram import Bot
from dishka import Provider, Scope, alias, provide, provide_all
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.application.administration.chat_log import ChatLogService
from timetabler.application.administration.settings import SettingsService
from timetabler.application.administration.stats import StatsService
from timetabler.application.mass_broadcast.audience import AudienceService
from timetabler.application.mass_broadcast.service import MassBroadcastService
from timetabler.application.ports import CreatorNotifier, MassSender, ScheduleParser, ScheduleSender
from timetabler.application.ports.sheet_reader import SheetValuesReader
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
        ChannelService,
        GroupChatService,
        ChatLogService,
        StudyGroupService,
        SheetsService,
        SettingsService,
        StatsService,
        AudienceService,
        RevisionService,
        LessonTimingResolver,
        SheetSnapshotReader,
        DetectRevision,
    )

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


class SheetsProvider(Provider):
    scope = Scope.APP

    sheet_values_reader = alias(source=GoogleSheetsClient, provides=SheetValuesReader)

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
