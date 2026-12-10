from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

engine = create_async_engine(
    get_settings().async_database_url,
    echo=False,
    pool_pre_ping=True,
    # Statement parameters can hold personal data; keep them out of error
    # messages and therefore out of the logs.
    hide_parameters=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that provides one session per request."""
    async with AsyncSessionLocal() as session:
        yield session
