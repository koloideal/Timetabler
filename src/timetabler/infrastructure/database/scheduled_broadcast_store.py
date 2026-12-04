from datetime import datetime

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from timetabler.application.exceptions import StorageError
from timetabler.application.models import ScheduledBroadcast
from timetabler.application.ports.scheduled_broadcast_store import ScheduledBroadcastStore
from timetabler.infrastructure.database.dao import ScheduledBroadcastsDAO


class SqlScheduledBroadcastStore(ScheduledBroadcastStore):
    def __init__(self, session_maker: async_sessionmaker[AsyncSession]) -> None:
        self._session_maker = session_maker

    async def create(
        self,
        label: str,
        src_chat_id: int,
        src_message_ids: list[int],
        run_at: datetime,
        user_ids: list[int],
        chat_ids: list[int],
    ) -> int:
        try:
            async with self._session_maker() as session, session.begin():
                return await ScheduledBroadcastsDAO(session).create(
                    label,
                    src_chat_id,
                    src_message_ids,
                    run_at,
                    user_ids,
                    chat_ids,
                )
        except StorageError:
            raise
        except SQLAlchemyError as exc:
            raise StorageError("Cannot persist scheduled broadcast") from exc

    async def delete(self, row_id: int) -> None:
        try:
            async with self._session_maker() as session, session.begin():
                await ScheduledBroadcastsDAO(session).delete(row_id)
        except StorageError:
            raise
        except SQLAlchemyError as exc:
            raise StorageError("Cannot delete scheduled broadcast") from exc

    async def list_all(self) -> list[ScheduledBroadcast]:
        try:
            async with self._session_maker() as session:
                return await ScheduledBroadcastsDAO(session).list_all()
        except StorageError:
            raise
        except SQLAlchemyError as exc:
            raise StorageError("Cannot restore scheduled broadcasts") from exc
