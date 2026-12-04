import asyncio
import logging
import traceback

from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from timetabler.application.models import DeliveryKind, DeliveryStatus
from timetabler.application.scheduling.publishing.channel_delivery import ChannelDeliveryService
from timetabler.application.scheduling.publishing.direct_message_delivery import DirectMessageDeliveryService
from timetabler.application.scheduling.publishing.group_chat_delivery import GroupChatDeliveryService
from timetabler.application.scheduling.publishing.planning import BroadcastAudience
from timetabler.domain.revisions import Revision
from timetabler.domain.schedule import DaySchedule
from timetabler.infrastructure.config.app import RevisionsConfig
from timetabler.infrastructure.database.dao import DeliveriesDAO, GroupChatsDAO


class RevisionDeliveryExecutor:
    def __init__(
        self,
        session: AsyncSession,
        deliveries_dao: DeliveriesDAO,
        group_chats_dao: GroupChatsDAO,
        channel_delivery: ChannelDeliveryService,
        group_chat_delivery: GroupChatDeliveryService,
        direct_delivery: DirectMessageDeliveryService,
        config: RevisionsConfig,
    ) -> None:
        self.session = session
        self.deliveries_dao = deliveries_dao
        self.group_chats_dao = group_chats_dao
        self.channel_delivery = channel_delivery
        self.group_chat_delivery = group_chat_delivery
        self.direct_delivery = direct_delivery
        self.config = config
        self._logger = logging.getLogger(__name__)

    async def execute(
        self,
        revision: Revision,
        day: DaySchedule,
        audience: BroadcastAudience,
        changed: set[int],
        changed_teachers: set[str],
    ) -> dict[DeliveryKind, list[int]]:
        stats = {kind: [0, 0] for kind in DeliveryKind}
        pending = await self.deliveries_dao.get_pending(revision.id)
        pending.sort(key=lambda delivery: delivery.kind != DeliveryKind.CHANNEL)
        for delivery in pending:
            try:
                if delivery.kind == DeliveryKind.CHANNEL:
                    ok, error = await self.channel_delivery.publish_revision(
                        delivery.chat_id, revision, day
                    )
                elif delivery.kind == DeliveryKind.CHAT:
                    chat = audience.group_chats.get(
                        delivery.chat_id
                    ) or await self.group_chats_dao.get_by_id(delivery.chat_id)
                    if chat is None:
                        ok, error = False, "chat not found"
                    else:
                        ok, error = await self.group_chat_delivery.publish_revision(
                            chat, revision, day, changed
                        )
                else:
                    ok, error = await self.direct_delivery.publish_revision(
                        delivery.chat_id,
                        revision,
                        day,
                        changed,
                        changed_teachers,
                    )
            except TelegramAPIError as e:
                self._logger.exception(
                    "Delivery %s (%s to %s) failed on Telegram API",
                    delivery.id,
                    delivery.kind,
                    delivery.chat_id,
                )
                ok, error = False, f"{type(e).__name__}: {e}"
            except Exception as e:
                self._logger.exception(
                    "Delivery %s (%s to %s) crashed",
                    delivery.id,
                    delivery.kind,
                    delivery.chat_id,
                )
                tail = "".join(traceback.format_tb(e.__traceback__)[-2:]).strip()
                ok, error = False, f"{type(e).__name__}: {e}\n{tail}"
            stats[delivery.kind][0 if ok else 1] += 1
            await self.deliveries_dao.set_status(
                delivery.id,
                DeliveryStatus.SENT if ok else DeliveryStatus.FAILED,
                error if not ok else None,
            )
            await self.session.commit()
            await asyncio.sleep(self.config.send_delay_seconds)
        return stats
