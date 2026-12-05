from typing import Any

from sqlalchemy.engine import CursorResult, Result
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Executable

from timetabler.application.exceptions import StorageError


class SqlAlchemyDAO:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def execute(self, statement: Executable) -> Result[Any]:
        try:
            return await self.session.execute(statement)
        except DBAPIError as exc:
            raise StorageError("database operation failed") from exc

    async def scalar(self, statement: Executable) -> Any:
        try:
            return await self.session.scalar(statement)
        except DBAPIError as exc:
            raise StorageError("database operation failed") from exc

    async def flush(self) -> None:
        try:
            await self.session.flush()
        except DBAPIError as exc:
            raise StorageError("database operation failed") from exc

    def cursor_rowcount(self, result: Result[Any]) -> int:
        assert isinstance(result, CursorResult)
        return result.rowcount
