import hashlib
import json
import random
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from asyncpg import Pool, Record

from src.worker.error import IngestionError, InvalidDelivery, LostLease
from src.worker.extraction.schema import Extraction
from src.worker.schema import EVENTS, QUEUE, ROUTE, WORK, Claim, IngestionEvent, Revision

if TYPE_CHECKING:
    from asyncpg.pool import PoolConnectionProxy


@dataclass(frozen=True)
class JobRows:
    workspace: Record
    source: Record
    revision: Record
    job: Record
    checked_at: datetime

    @property
    def eligible(self) -> bool:
        return bool(
            self.workspace["eligible"]
            and self.source["deleted_at"] is None
            and self.source["target_version"] == self.revision["version"]
        )

    @property
    def live(self) -> bool:
        expires: datetime | None = self.job["lease_until"]
        return expires is not None and expires > self.checked_at

    @property
    def early(self) -> bool:
        due: datetime | None = self.job["next_attempt_at"]
        return due is not None and due > self.checked_at


async def lock_job(connection: "PoolConnectionProxy", event: IngestionEvent) -> JobRows:
    # Desk locks the workspace before updating sources/jobs during workspace deletion.
    workspace = await connection.fetchrow(
        """SELECT w.user_id, w.deleted_at IS NULL AND u.deleted_at IS NULL
                       AND u.status = 'active' AS eligible
           FROM workspaces w JOIN users u ON u.id = w.user_id
           WHERE w.id=$1 FOR SHARE OF w, u""",
        event.workspace_id,
    )
    source = await connection.fetchrow(
        "SELECT * FROM sources WHERE workspace_id=$1 AND id=$2 FOR UPDATE",
        event.workspace_id,
        event.source_id,
    )
    revision = await connection.fetchrow(
        """SELECT * FROM source_versions WHERE workspace_id=$1 AND source_id=$2 AND version=$3
           FOR UPDATE""",
        event.workspace_id,
        event.source_id,
        event.version,
    )
    if not (workspace and source and revision):
        raise InvalidDelivery
    job = await connection.fetchrow(
        """SELECT * FROM ingestion_jobs WHERE workspace_id=$1 AND source_version_id=$2 AND id=$3
           FOR UPDATE""",
        event.workspace_id,
        revision["id"],
        event.job_id,
    )
    if job is None:
        raise InvalidDelivery
    checked_at: datetime = await connection.fetchval("SELECT clock_timestamp()")
    return JobRows(workspace, source, revision, job, checked_at)


async def verify_dispatch(
    connection: "PoolConnectionProxy", event: IngestionEvent, correlation: UUID
) -> None:
    dispatch = await connection.fetchrow(
        """SELECT payload::text AS body, correlation_id FROM outbox_events
           WHERE id=$1 AND aggregate_id=$2 AND event_type=$3""",
        event.event_id,
        event.job_id,
        ROUTE,
    )
    if (
        dispatch is None
        or dispatch["correlation_id"] != correlation
        or IngestionEvent.model_validate_json(dispatch["body"]) != event
    ):
        raise InvalidDelivery


async def cancel_job(connection: "PoolConnectionProxy", rows: JobRows) -> None:
    await connection.execute(
        """UPDATE ingestion_jobs SET status='cancelled', lease_owner=NULL, lease_until=NULL,
             next_attempt_at=NULL, completed_at=now(), updated_at=now() WHERE id=$1""",
        rows.job["id"],
    )
    await connection.execute(
        """UPDATE source_versions SET status='cancelled' WHERE id=$1
           AND status IN ('queued','processing')""",
        rows.revision["id"],
    )


async def enqueue(
    connection: "PoolConnectionProxy",
    event: IngestionEvent,
    correlation: UUID,
    *,
    attempt: int | None = None,
    delay: float = 0,
    chunks: int = 0,
    coverage: str = "complete",
) -> UUID:
    event_id = uuid4()
    now = datetime.now(UTC)
    payload = event.model_dump(mode="json")
    payload.update(event_id=str(event_id), occurred_at=now.isoformat())
    if attempt is None:
        route = "source.ready.v1"
        payload.pop("attempt")
        payload.update(type=route, chunk_count=chunks, coverage=coverage)
        key = f"{route}:{event.job_id}"
        exchange = EVENTS
    else:
        route = ROUTE
        payload["attempt"] = attempt
        key = f"{route}:{event.job_id}:{attempt}"
        exchange = WORK
    await connection.execute(
        """INSERT INTO outbox_events
           (id,event_type,aggregate_id,correlation_id,deduplication_key,
            exchange_name,routing_key,payload,available_at)
           VALUES ($1,$2,$3,$4,$5,$6,$2,$7::jsonb,clock_timestamp()+$8::interval)""",
        event_id,
        route,
        event.job_id,
        correlation,
        key,
        exchange,
        json.dumps(payload),
        timedelta(seconds=delay),
    )
    return event_id


async def fail_or_retry(
    connection: "PoolConnectionProxy", claim: Claim, rows: JobRows, error: IngestionError
) -> str:
    event = claim.event
    if error.retryable and event.attempt < rows.job["max_attempts"]:
        attempt = event.attempt + 1
        delay = max(
            error.retry_after, random.uniform(1, min(40, 10 * 2 ** min(event.attempt - 1, 2)))
        )
        event_id = await enqueue(connection, event, claim.correlation, attempt=attempt, delay=delay)
        await connection.execute(
            """UPDATE ingestion_jobs SET status='retry_wait', attempt=$2, last_event_id=$3,
               next_attempt_at=(SELECT available_at FROM outbox_events WHERE id=$3),
               lease_owner=NULL, lease_until=NULL, error_code=$4, error_message=$5,
               updated_at=now() WHERE id=$1""",
            event.job_id,
            attempt,
            event_id,
            error.code,
            error.message,
        )
        return "retry"
    await connection.execute(
        """UPDATE ingestion_jobs SET status='failed', lease_owner=NULL, lease_until=NULL,
           next_attempt_at=NULL, error_code=$2, error_message=$3, failed_at=now(),
           completed_at=now(), updated_at=now() WHERE id=$1""",
        event.job_id,
        error.code,
        error.message,
    )
    await connection.execute(
        "UPDATE source_versions SET status='failed' WHERE id=$1", claim.revision.id
    )
    return "failed"


class Repository:
    def __init__(self, pool: Pool, owner: str, lease_seconds: int) -> None:
        self.pool = pool
        self.owner = owner
        self.lease = timedelta(seconds=lease_seconds)

    async def claim(self, event: IngestionEvent, correlation: UUID) -> Claim | None:
        async with self.pool.acquire() as connection, connection.transaction():
            await verify_dispatch(connection, event, correlation)
            rows = await lock_job(connection, event)
            job = rows.job
            if job["attempt"] != event.attempt or job["last_event_id"] != event.event_id:
                if job["attempt"] > event.attempt:
                    return None
                raise InvalidDelivery
            if job["status"] in ("completed", "failed", "cancelled"):
                return None
            if not rows.eligible:
                await cancel_job(connection, rows)
                return None
            if job["status"] == "running":
                return None  # The recovery loop owns expired claims.
            if rows.early:
                raise InvalidDelivery
            generation: int = await connection.fetchval(
                """UPDATE ingestion_jobs SET status='running', lease_owner=$2,
                   lease_until=clock_timestamp()+$3::interval, lease_generation=lease_generation+1,
                   started_at=coalesce(started_at,now()), next_attempt_at=NULL, updated_at=now()
                   WHERE id=$1 RETURNING lease_generation""",
                event.job_id,
                self.owner,
                self.lease,
            )
            await connection.execute(
                "UPDATE source_versions SET status='processing' WHERE id=$1", rows.revision["id"]
            )
            return Claim(
                event,
                correlation,
                rows.workspace["user_id"],
                rows.source["title"],
                Revision.model_validate(dict(rows.revision)),
                self.owner,
                generation,
            )

    @asynccontextmanager
    async def fenced(self, claim: Claim) -> AsyncGenerator[tuple["PoolConnectionProxy", JobRows]]:
        async with self.pool.acquire() as connection, connection.transaction():
            try:
                rows = await lock_job(connection, claim.event)
            except InvalidDelivery as exc:
                raise LostLease from exc
            job = rows.job
            if (
                not rows.eligible
                or rows.workspace["user_id"] != claim.user_id
                or rows.revision["id"] != claim.revision.id
                or rows.revision["status"] != "processing"
                or job["status"] != "running"
                or job["attempt"] != claim.event.attempt
                or job["last_event_id"] != claim.event.event_id
                or job["lease_owner"] != claim.owner
                or job["lease_generation"] != claim.generation
                or not rows.live
            ):
                raise LostLease
            yield connection, rows
            if await connection.fetchval(
                "SELECT clock_timestamp() >= $1::timestamptz", job["lease_until"]
            ):
                raise LostLease

    async def renew(self, claim: Claim) -> None:
        async with self.fenced(claim) as (connection, _):
            await connection.execute(
                """UPDATE ingestion_jobs SET lease_until=clock_timestamp()+$2::interval,
                   updated_at=now() WHERE id=$1""",
                claim.event.job_id,
                self.lease,
            )

    async def stage(self, claim: Claim, stage: str) -> None:
        async with self.fenced(claim) as (connection, _):
            await connection.execute(
                "UPDATE ingestion_jobs SET stage=$2,updated_at=now() WHERE id=$1",
                claim.event.job_id,
                stage,
            )

    async def record_extraction(self, claim: Claim, extraction: Extraction) -> None:
        async with self.fenced(claim) as (connection, _):
            await connection.execute(
                """UPDATE source_versions SET content_type=$2,mime_type=$3,coverage=$4::jsonb
                   WHERE id=$1""",
                claim.revision.id,
                extraction.content_type,
                extraction.mime_type,
                json.dumps({"status": extraction.coverage, "warnings": extraction.warnings}),
            )
            if not extraction.ocr_units:
                return
            await connection.execute(
                """INSERT INTO usage_events
                   (user_id,workspace_id,source_version_id,deduplication_key,usage_type,
                    provider,model,quantity,unit)
                   VALUES ($1,$2,$3,$4,'ocr','local','tesseract',$5,'pages')
                   ON CONFLICT (deduplication_key) DO NOTHING""",
                claim.user_id,
                claim.event.workspace_id,
                claim.revision.id,
                f"index-ocr:{claim.revision.id}:{claim.generation}",
                extraction.ocr_units,
            )

    async def failure(
        self, event: IngestionEvent | None, correlation: UUID | None, body: bytes, reason: str
    ) -> None:
        await self.pool.execute(
            """INSERT INTO worker_failures
               (worker,queue_name,failure_key,event_id,correlation_id,error_code,error_message)
               VALUES ('index',$1,$2,$3,$4,$5,'Unassignable ingestion delivery.')
               ON CONFLICT (worker,queue_name,failure_key) DO UPDATE SET
               attempts=worker_failures.attempts+1,last_failed_at=clock_timestamp(),resolved_at=NULL""",
            QUEUE,
            hashlib.sha256(body).hexdigest(),
            event.event_id if event else None,
            correlation,
            reason,
        )

    async def recover_expired(self) -> None:
        candidates = await self.pool.fetch(
            """SELECT o.payload::text AS body, o.correlation_id
               FROM ingestion_jobs j JOIN outbox_events o ON j.last_event_id=o.id
               WHERE j.status='running' AND j.lease_until <= clock_timestamp()
               ORDER BY j.lease_until LIMIT 8"""
        )
        for candidate in candidates:
            event = IngestionEvent.model_validate_json(candidate["body"])
            async with self.pool.acquire() as connection, connection.transaction():
                rows = await lock_job(connection, event)
                job = rows.job
                if (
                    job["status"] != "running"
                    or rows.live
                    or job["last_event_id"] != event.event_id
                ):
                    continue
                if not rows.eligible:
                    await cancel_job(connection, rows)
                    continue
                claim = Claim(
                    event,
                    candidate["correlation_id"],
                    rows.workspace["user_id"],
                    rows.source["title"],
                    Revision.model_validate(dict(rows.revision)),
                    job["lease_owner"],
                    job["lease_generation"],
                )
                await fail_or_retry(
                    connection,
                    claim,
                    rows,
                    IngestionError(
                        "LEASE_EXPIRED",
                        "The worker stopped before completing the job.",
                        retryable=True,
                    ),
                )

    async def replay(self, job_id: UUID) -> bool:
        async with self.pool.acquire() as connection, connection.transaction():
            dispatch = await connection.fetchrow(
                """SELECT o.payload::text AS body, o.correlation_id
                   FROM ingestion_jobs j JOIN outbox_events o ON o.id=j.last_event_id
                   WHERE j.id=$1 AND j.status='failed'""",
                job_id,
            )
            if dispatch is None:
                return False
            event = IngestionEvent.model_validate_json(dispatch["body"])
            rows = await lock_job(connection, event)
            if (
                not rows.eligible
                or rows.revision["status"] != "failed"
                or rows.job["status"] != "failed"
                or rows.job["last_event_id"] != event.event_id
            ):
                return False
            attempt = event.attempt + 1
            event_id = await enqueue(connection, event, dispatch["correlation_id"], attempt=attempt)
            await connection.execute(
                """UPDATE ingestion_jobs SET status='queued', attempt=$2, last_event_id=$3,
                   max_attempts=greatest(max_attempts,$2), replay_count=replay_count+1,
                   completed_at=NULL, next_attempt_at=NULL, updated_at=now() WHERE id=$1""",
                job_id,
                attempt,
                event_id,
            )
            await connection.execute(
                "UPDATE source_versions SET status='queued' WHERE id=$1", rows.revision["id"]
            )
            return True
