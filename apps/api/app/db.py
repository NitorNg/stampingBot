from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings


def create_engine_for_url(database_url: str, *, echo: bool = False) -> AsyncEngine:
    """Create async SQLAlchemy engine configured for Supabase PgBouncer Transaction Pooling.

    Setting prepare_threshold=None disables server-side prepared statements in psycopg v3,
    preventing DuplicatePreparedStatement errors on PgBouncer port 6543.
    """
    return create_async_engine(
        database_url,
        echo=echo,
        pool_pre_ping=True,
        connect_args={"prepare_threshold": None},
    )


_settings = get_settings()
engine: AsyncEngine = create_engine_for_url(_settings.database_url)
AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
