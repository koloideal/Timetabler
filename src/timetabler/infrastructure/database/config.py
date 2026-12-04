from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine


def new_engine(db_url: str) -> AsyncEngine:
    return create_async_engine(
        db_url,
        pool_size=10,
        max_overflow=10,
        pool_pre_ping=True,
        connect_args={
            "timeout": 5,
            "command_timeout": 30,
        },
    )


def new_session_maker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, class_=AsyncSession, autoflush=False, expire_on_commit=False)
