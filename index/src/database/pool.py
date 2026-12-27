from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import asyncpg
from asyncpg import Pool

from src.config import Settings


@asynccontextmanager
async def database_pool(config: Settings) -> AsyncGenerator[Pool]:
    async with asyncpg.create_pool(
        config.database_url.get_secret_value(),
        min_size=0,
        max_size=config.concurrency + 3,
        command_timeout=8,
        timeout=5,
        server_settings={"lock_timeout": "4s"},
    ) as pool:
        yield pool


async def check_schema(pool: Pool) -> None:
    await pool.fetchval(
        """SELECT v.snapshot_ref, v.manifest_ref, j.lease_generation, c.accepted_ids,
                  vector_dims(p.embedding), o.correlation_id
           FROM source_versions v, ingestion_jobs j, ingestion_checkpoints c,
                chunks p, outbox_events o WHERE false"""
    )
