import asyncio

import pytest
from sqlalchemy.exc import DBAPIError, InvalidRequestError

from timetabler.application.exceptions import StorageError
from timetabler.infrastructure.database.dao.base import SqlAlchemyDAO


class _FailingSession:
    def __init__(self, error: DBAPIError | InvalidRequestError) -> None:
        self.error = error

    async def execute(self, statement):
        raise self.error

    async def scalar(self, statement):
        raise self.error

    async def flush(self):
        raise self.error


def test_dbapi_errors_are_normalized_to_storage_error() -> None:
    async def run() -> None:
        dao = SqlAlchemyDAO(_FailingSession(DBAPIError("SELECT 1", {}, Exception("boom"))))
        with pytest.raises(StorageError):
            await dao.flush()

    asyncio.run(run())


def test_sqlalchemy_programming_errors_are_not_masked() -> None:
    async def run() -> None:
        dao = SqlAlchemyDAO(_FailingSession(InvalidRequestError("wrong usage")))
        with pytest.raises(InvalidRequestError):
            await dao.flush()

    asyncio.run(run())
