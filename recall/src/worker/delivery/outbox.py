"""Scoped outbox relay publishing committed recall.task.v1 messages."""

from __future__ import annotations

import asyncio
import json

import asyncpg
import structlog

from src.config import Settings
from src.core.rabbitmq import RabbitMQClient
from src.worker.error import BrokerUnavailableError, UnroutableMessageError
from src.worker.utils import compute_retry_delay_seconds

logger = structlog.get_logger(__name__)


class RecallOutboxRelay:
    """Claims only Recall task outbox rows so Desk/Index events remain untouched."""

    def __init__(
        self,
        *,
        settings: Settings,
        pool: asyncpg.Pool,
        rabbit: RabbitMQClient,
    ) -> None:
        self._settings = settings
        self._pool = pool
        self._rabbit = rabbit
        self._owner_id = f"{settings.worker_id}-outbox"

    async def dispatch_once(self) -> int:
        async with self._pool.acquire() as conn, conn.transaction():
            rows = await conn.fetch(
                """
                WITH due AS (
                    SELECT id
                    FROM outbox_events
                    WHERE published_at IS NULL
                      AND event_type = 'recall.task'
                      AND routing_key = $4
                      AND available_at <= clock_timestamp()
                      AND (lease_until IS NULL OR lease_until <= clock_timestamp())
                    ORDER BY available_at ASC, id ASC
                    LIMIT $1
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE outbox_events AS o
                SET lease_owner = $2,
                    lease_generation = o.lease_generation + 1,
                    lease_until = clock_timestamp() + ($3 * interval '1 second'),
                    dispatch_attempts = o.dispatch_attempts + 1
                FROM due
                WHERE o.id = due.id
                RETURNING o.id, o.correlation_id, o.exchange_name, o.routing_key,
                          o.payload, o.dispatch_attempts, o.lease_generation
                """,
                self._settings.outbox_batch_size,
                self._owner_id,
                self._settings.outbox_lease_seconds,
                self._settings.rabbitmq_work_routing_key,
            )

        published = 0
        for row in rows:
            event_id = row["id"]
            correlation_id = row["correlation_id"]
            generation = int(row["lease_generation"])
            attempts = int(row["dispatch_attempts"])
            payload_raw = row["payload"]
            body = (
                payload_raw.encode("utf-8")
                if isinstance(payload_raw, str)
                else json.dumps(payload_raw).encode("utf-8")
            )
            try:
                await self._rabbit.publish_confirmed(
                    exchange_name=row["exchange_name"],
                    routing_key=row["routing_key"],
                    message_id=str(event_id),
                    correlation_id=str(correlation_id),
                    body=body,
                    mandatory=True,
                )
            except (BrokerUnavailableError, UnroutableMessageError) as exc:
                delay_ms = int(
                    compute_retry_delay_seconds(
                        attempts,
                        base_seconds=1.0,
                        max_seconds=32.0,
                    )
                    * 1000
                )
                async with self._pool.acquire() as conn:
                    await conn.execute(
                        """
                        UPDATE outbox_events
                        SET lease_owner = NULL,
                            lease_until = NULL,
                            available_at = clock_timestamp() + ($4 * interval '1 millisecond')
                        WHERE id = $1
                          AND lease_owner = $2
                          AND lease_generation = $3
                          AND published_at IS NULL
                        """,
                        event_id,
                        self._owner_id,
                        generation,
                        delay_ms,
                    )
                logger.warning(
                    "outbox_publish_failed",
                    event_id=str(event_id),
                    correlation_id=str(correlation_id),
                    error_code=exc.code,
                )
                continue

            async with self._pool.acquire() as conn:
                await conn.execute(
                    """
                    UPDATE outbox_events
                    SET published_at = clock_timestamp(),
                        lease_owner = NULL,
                        lease_until = NULL
                    WHERE id = $1
                      AND lease_owner = $2
                      AND lease_generation = $3
                    """,
                    event_id,
                    self._owner_id,
                    generation,
                )
            published += 1
        return published

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            if self._rabbit.is_connected:
                try:
                    await self.dispatch_once()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning("outbox_relay_error", error=type(exc).__name__)
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=self._settings.outbox_poll_interval_seconds,
                )
            except TimeoutError:
                continue
