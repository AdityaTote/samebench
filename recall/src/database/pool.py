"""asyncpg pool creation and health checking."""

from __future__ import annotations

import asyncpg

from src.config import Settings

type DbConnection = asyncpg.Connection | asyncpg.pool.PoolConnectionProxy


async def create_pool(settings: Settings) -> asyncpg.Pool:
    """Create the shared PostgreSQL pool with explicit command timeouts."""
    return await asyncpg.create_pool(
        dsn=settings.database_url,
        min_size=settings.database_min_pool_size,
        max_size=settings.database_max_pool_size,
        command_timeout=settings.database_command_timeout_seconds,
    )


async def ping_pool(pool: asyncpg.Pool, timeout_seconds: float = 3.0) -> None:
    """Verify PostgreSQL connectivity and baseline Recall table visibility."""
    async with pool.acquire(timeout=timeout_seconds) as conn:
        await conn.fetchval("SELECT 1 FROM post_call_jobs LIMIT 0", timeout=timeout_seconds)
