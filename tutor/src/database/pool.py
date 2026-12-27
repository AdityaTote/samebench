import asyncpg

from src.config import Settings

type DbConnection = asyncpg.Connection | asyncpg.pool.PoolConnectionProxy


async def create_pool(settings: Settings) -> asyncpg.Pool:
    return await asyncpg.create_pool(
        dsn=settings.database_url.get_secret_value(),
        min_size=settings.database_min_pool_size,
        max_size=settings.database_max_pool_size,
        command_timeout=settings.database_command_timeout_seconds,
    )
