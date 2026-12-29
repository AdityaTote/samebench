"""Shared PostgreSQL persistence for Recall scheduling, claims, retries, and diagnostics."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import asyncpg

from src.database.pool import DbConnection
from src.worker.schema import (
    ALL_TASK_TYPES,
    JobClaim,
    SessionContext,
    TaskType,
    TranscriptTurnRecord,
)
from src.worker.utils import compute_retry_delay_seconds, sanitize_error_message


def _build_task_payload(
    *,
    job_id: UUID,
    session_id: UUID,
    task_type: TaskType,
    attempt: int,
) -> dict[str, Any]:
    return {
        "event_type": "recall.task",
        "aggregate_id": str(job_id),
        "deduplication_key": f"recall:{job_id}:{attempt}",
        "payload": {
            "version": 1,
            "job_id": str(job_id),
            "task_type": task_type.value,
            "session_id": str(session_id),
            "attempt": attempt,
        },
    }


async def verify_job_lease_on_conn(
    conn: DbConnection,
    claim: JobClaim,
) -> bool:
    """Lock and verify that claim's job lease and ownership chain are still active."""
    row = await conn.fetchrow(
        """
        SELECT j.id
        FROM post_call_jobs AS j
        JOIN sessions AS s ON s.id = j.session_id
        JOIN workspaces AS w ON w.id = s.workspace_id
        JOIN users AS u ON u.id = s.user_id
        WHERE j.id = $1
          AND j.session_id = $2
          AND j.task_type = $3
          AND j.attempt = $4
          AND j.status = 'running'
          AND j.lease_owner = $5
          AND j.lease_generation = $6
          AND j.lease_until > clock_timestamp()
          AND s.status = 'ended'
          AND w.deleted_at IS NULL
          AND u.status = 'active'
          AND u.deleted_at IS NULL
        FOR UPDATE OF j
        """,
        claim.job_id,
        claim.session_id,
        claim.task_type.value,
        claim.attempt,
        claim.lease_owner,
        claim.lease_generation,
    )
    return row is not None


async def complete_job_on_conn(conn: DbConnection, claim: JobClaim) -> bool:
    """Mark a running job completed under its active lease guard."""
    row = await conn.fetchrow(
        """
        UPDATE post_call_jobs
        SET status = 'completed',
            completed_at = now(),
            error_code = NULL,
            error_message = NULL,
            failed_at = NULL,
            lease_owner = NULL,
            lease_until = NULL,
            next_attempt_at = NULL,
            updated_at = now()
        WHERE id = $1
          AND status = 'running'
          AND attempt = $2
          AND lease_owner = $3
          AND lease_generation = $4
          AND lease_until > clock_timestamp()
        RETURNING id
        """,
        claim.job_id,
        claim.attempt,
        claim.lease_owner,
        claim.lease_generation,
    )
    return row is not None


async def record_usage_event_on_conn(
    conn: DbConnection,
    *,
    user_id: UUID,
    workspace_id: UUID,
    session_id: UUID,
    deduplication_key: str,
    usage_type: str,
    unit: str,
    quantity: int | Decimal,
    provider: str | None = None,
    model: str | None = None,
) -> None:
    """Record one provider or storage usage measurement idempotently."""
    qty = Decimal(quantity)
    if qty < 0:
        return
    await conn.execute(
        """
        INSERT INTO usage_events (
            user_id, workspace_id, session_id, deduplication_key,
            usage_type, provider, model, quantity, unit
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
        ON CONFLICT (deduplication_key) DO NOTHING
        """,
        user_id,
        workspace_id,
        session_id,
        deduplication_key,
        usage_type,
        provider,
        model,
        qty,
        unit,
    )


class WorkerRepository:
    """Stateless repository for Recall scheduling, leasing, retries, and failure diagnostics."""

    @staticmethod
    async def load_session_context(
        conn: DbConnection,
        session_id: UUID,
    ) -> SessionContext | None:
        row = await conn.fetchrow(
            """
            SELECT s.id AS session_id,
                   s.user_id,
                   s.workspace_id,
                   s.status,
                   s.ended_at,
                   s.title,
                   s.title_edited_at,
                   w.title AS workspace_title,
                   w.learning_objective,
                   w.custom_instructions,
                   s.initial_instruction,
                   u.status AS user_status,
                   u.deleted_at AS user_deleted_at,
                   w.deleted_at AS workspace_deleted_at,
                   p.preferred_language
            FROM sessions AS s
            JOIN workspaces AS w ON w.id = s.workspace_id
            JOIN users AS u ON u.id = s.user_id
            LEFT JOIN user_profiles AS p ON p.user_id = s.user_id
            WHERE s.id = $1
            """,
            session_id,
        )
        if row is None:
            return None
        return SessionContext(**dict(row))

    @staticmethod
    async def count_turns_by_finality(
        conn: DbConnection,
        session_id: UUID,
    ) -> tuple[int, int]:
        """Return (final_count, non_final_count) for a session."""
        row = await conn.fetchrow(
            """
            SELECT
                COUNT(*) FILTER (WHERE is_final = true) AS final_count,
                COUNT(*) FILTER (WHERE is_final = false) AS non_final_count
            FROM transcript_turns
            WHERE session_id = $1
            """,
            session_id,
        )
        assert row is not None
        return int(row["final_count"]), int(row["non_final_count"])

    @staticmethod
    async def load_final_turns(
        conn: DbConnection,
        session_id: UUID,
    ) -> list[TranscriptTurnRecord]:
        rows = await conn.fetch(
            """
            SELECT id, sequence_no, speaker, content, start_ms, end_ms, interrupted, citations
            FROM transcript_turns
            WHERE session_id = $1 AND is_final = true
            ORDER BY sequence_no ASC
            """,
            session_id,
        )
        turns: list[TranscriptTurnRecord] = []
        for row in rows:
            raw_citations = row["citations"]
            if isinstance(raw_citations, str):
                citations = json.loads(raw_citations)
            elif isinstance(raw_citations, list):
                citations = raw_citations
            else:
                citations = []
            turns.append(
                TranscriptTurnRecord(
                    id=row["id"],
                    sequence_no=int(row["sequence_no"]),
                    speaker=row["speaker"],
                    content=row["content"],
                    start_ms=int(row["start_ms"]),
                    end_ms=int(row["end_ms"]) if row["end_ms"] is not None else None,
                    interrupted=bool(row["interrupted"]),
                    citations=citations,
                )
            )
        return turns

    @staticmethod
    async def schedule_missing_jobs(
        pool: asyncpg.Pool,
        *,
        session_id: UUID,
        correlation_id: UUID,
        work_exchange: str,
        work_routing_key: str,
        max_attempts: int,
    ) -> list[tuple[UUID, TaskType]]:
        """Atomically insert missing post_call_jobs and their outbox dispatch rows."""
        created: list[tuple[UUID, TaskType]] = []
        async with pool.acquire() as conn, conn.transaction():
            # Lock the session row so concurrent duplicate completion deliveries serialize cleanly.
            locked = await conn.fetchval(
                "SELECT id FROM sessions WHERE id = $1 AND status = 'ended' FOR UPDATE",
                session_id,
            )
            if locked is None:
                return created

            for task_type in ALL_TASK_TYPES:
                job_row = await conn.fetchrow(
                    """
                    INSERT INTO post_call_jobs (
                        session_id, task_type, status, attempt, max_attempts
                    )
                    VALUES ($1, $2, 'queued', 1, $3)
                    ON CONFLICT (session_id, task_type) DO NOTHING
                    RETURNING id, attempt
                    """,
                    session_id,
                    task_type.value,
                    max_attempts,
                )
                if job_row is None:
                    continue
                job_id: UUID = job_row["id"]
                attempt = int(job_row["attempt"])
                event_id = uuid4()
                envelope = _build_task_payload(
                    job_id=job_id,
                    session_id=session_id,
                    task_type=task_type,
                    attempt=attempt,
                )
                await conn.execute(
                    """
                    INSERT INTO outbox_events (
                        id, event_type, aggregate_id, correlation_id,
                        deduplication_key, exchange_name, routing_key, payload
                    )
                    VALUES ($1, 'recall.task', $2, $3, $4, $5, $6, $7::jsonb)
                    """,
                    event_id,
                    job_id,
                    correlation_id,
                    envelope["deduplication_key"],
                    work_exchange,
                    work_routing_key,
                    json.dumps(envelope),
                )
                await conn.execute(
                    "UPDATE post_call_jobs SET last_event_id = $2, updated_at = now()"
                    " WHERE id = $1",
                    job_id,
                    event_id,
                )
                created.append((job_id, task_type))
        return created

    @staticmethod
    async def upsert_worker_failure(
        pool: asyncpg.Pool,
        *,
        queue_name: str,
        failure_key: str,
        event_id: UUID | None,
        correlation_id: UUID | None,
        error_code: str,
        error_message: str,
    ) -> None:
        safe_msg = sanitize_error_message(error_message)
        async with pool.acquire(timeout=5.0) as conn:
            await conn.execute(
                """
                INSERT INTO worker_failures (
                    worker, queue_name, failure_key, event_id, correlation_id,
                    error_code, error_message, attempts
                )
                VALUES ('recall', $1, $2, $3, $4, $5, $6, 1)
                ON CONFLICT (worker, queue_name, failure_key) DO UPDATE
                SET attempts = worker_failures.attempts + 1,
                    last_failed_at = now(),
                    error_code = EXCLUDED.error_code,
                    error_message = EXCLUDED.error_message,
                    event_id = COALESCE(EXCLUDED.event_id, worker_failures.event_id),
                    correlation_id = COALESCE(
                        EXCLUDED.correlation_id, worker_failures.correlation_id
                    )
                """,
                queue_name,
                failure_key,
                event_id,
                correlation_id,
                error_code,
                safe_msg,
            )

    @staticmethod
    async def lookup_job_state(
        pool: asyncpg.Pool,
        job_id: UUID,
    ) -> dict[str, Any] | None:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT j.id, j.session_id, j.task_type, j.status, j.attempt, j.max_attempts,
                       j.last_event_id, j.next_attempt_at, j.lease_until,
                       s.user_id, s.workspace_id, s.status AS session_status,
                       w.deleted_at AS workspace_deleted_at,
                       u.status AS user_status, u.deleted_at AS user_deleted_at
                FROM post_call_jobs AS j
                JOIN sessions AS s ON s.id = j.session_id
                JOIN workspaces AS w ON w.id = s.workspace_id
                JOIN users AS u ON u.id = s.user_id
                WHERE j.id = $1
                """,
                job_id,
            )
            return dict(row) if row is not None else None

    @staticmethod
    async def claim_job(
        pool: asyncpg.Pool,
        *,
        job_id: UUID,
        session_id: UUID,
        task_type: TaskType,
        attempt: int,
        event_id: UUID,
        correlation_id: UUID,
        worker_id: str,
        lease_seconds: int,
    ) -> JobClaim | None:
        """Atomically claim an eligible job matching the validated delivery event."""
        async with pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE post_call_jobs AS j
                SET status = 'running',
                    lease_owner = $6,
                    lease_generation = j.lease_generation + 1,
                    lease_until = clock_timestamp() + ($7 * interval '1 second'),
                    started_at = COALESCE(j.started_at, now()),
                    next_attempt_at = NULL,
                    updated_at = now()
                FROM sessions AS s
                JOIN workspaces AS w ON w.id = s.workspace_id
                JOIN users AS u ON u.id = s.user_id
                WHERE j.id = $1
                  AND j.session_id = $2
                  AND j.task_type = $3
                  AND j.attempt = $4
                  AND j.last_event_id = $5
                  AND j.status IN ('queued', 'retry_wait')
                  AND (j.next_attempt_at IS NULL OR j.next_attempt_at <= clock_timestamp())
                  AND s.id = j.session_id
                  AND s.status = 'ended'
                  AND w.deleted_at IS NULL
                  AND u.status = 'active'
                  AND u.deleted_at IS NULL
                RETURNING j.id, j.session_id, s.user_id, s.workspace_id, j.task_type,
                          j.attempt, j.max_attempts, j.lease_owner, j.lease_generation,
                          j.lease_until, j.created_at
                """,
                job_id,
                session_id,
                task_type.value,
                attempt,
                event_id,
                worker_id,
                lease_seconds,
            )
            if row is None:
                return None
            return JobClaim(
                job_id=row["id"],
                session_id=row["session_id"],
                user_id=row["user_id"],
                workspace_id=row["workspace_id"],
                task_type=TaskType(row["task_type"]),
                attempt=int(row["attempt"]),
                max_attempts=int(row["max_attempts"]),
                lease_owner=row["lease_owner"],
                lease_generation=int(row["lease_generation"]),
                lease_until=row["lease_until"],
                event_id=event_id,
                correlation_id=correlation_id,
                created_at=row["created_at"],
            )

    @staticmethod
    async def renew_lease(
        pool: asyncpg.Pool,
        *,
        claim: JobClaim,
        lease_seconds: int,
    ) -> datetime | None:
        async with pool.acquire() as conn:
            return await conn.fetchval(
                """
                UPDATE post_call_jobs
                SET lease_until = clock_timestamp() + ($4 * interval '1 second'),
                    updated_at = now()
                WHERE id = $1
                  AND status = 'running'
                  AND lease_owner = $2
                  AND lease_generation = $3
                  AND lease_until > clock_timestamp()
                RETURNING lease_until
                """,
                claim.job_id,
                claim.lease_owner,
                claim.lease_generation,
                lease_seconds,
            )

    @staticmethod
    async def schedule_retry_or_fail(
        pool: asyncpg.Pool,
        *,
        claim: JobClaim,
        error_code: str,
        error_message: str,
        force_terminal: bool,
        work_exchange: str,
        work_routing_key: str,
        retry_base_seconds: float,
        retry_max_seconds: float,
    ) -> str:
        """Atomically move a running job to retry_wait (+ outbox) or failed.

        Returns one of: 'retry', 'failed', 'lease_lost'.
        """
        safe_msg = sanitize_error_message(error_message)
        async with pool.acquire() as conn, conn.transaction():
            locked = await conn.fetchrow(
                """
                SELECT attempt, max_attempts
                FROM post_call_jobs
                WHERE id = $1
                  AND status = 'running'
                  AND lease_owner = $2
                  AND lease_generation = $3
                  AND lease_until > clock_timestamp()
                FOR UPDATE
                """,
                claim.job_id,
                claim.lease_owner,
                claim.lease_generation,
            )
            if locked is None:
                return "lease_lost"

            attempt = int(locked["attempt"])
            max_attempts = int(locked["max_attempts"])
            if not force_terminal and attempt < max_attempts:
                next_attempt = attempt + 1
                delay = compute_retry_delay_seconds(
                    attempt,
                    base_seconds=retry_base_seconds,
                    max_seconds=retry_max_seconds,
                )
                available_at = datetime.now(UTC) + timedelta(seconds=delay)
                event_id = uuid4()
                envelope = _build_task_payload(
                    job_id=claim.job_id,
                    session_id=claim.session_id,
                    task_type=claim.task_type,
                    attempt=next_attempt,
                )
                await conn.execute(
                    """
                    INSERT INTO outbox_events (
                        id, event_type, aggregate_id, correlation_id,
                        deduplication_key, exchange_name, routing_key, payload, available_at
                    )
                    VALUES ($1, 'recall.task', $2, $3, $4, $5, $6, $7::jsonb, $8)
                    """,
                    event_id,
                    claim.job_id,
                    claim.correlation_id,
                    envelope["deduplication_key"],
                    work_exchange,
                    work_routing_key,
                    json.dumps(envelope),
                    available_at,
                )
                await conn.execute(
                    """
                    UPDATE post_call_jobs
                    SET status = 'retry_wait',
                        attempt = $2,
                        next_attempt_at = $3,
                        last_event_id = $4,
                        error_code = $5,
                        error_message = $6,
                        lease_owner = NULL,
                        lease_until = NULL,
                        updated_at = now()
                    WHERE id = $1
                    """,
                    claim.job_id,
                    next_attempt,
                    available_at,
                    event_id,
                    error_code,
                    safe_msg,
                )
                return "retry"

            await conn.execute(
                """
                UPDATE post_call_jobs
                SET status = 'failed',
                    failed_at = now(),
                    completed_at = now(),
                    error_code = $2,
                    error_message = $3,
                    lease_owner = NULL,
                    lease_until = NULL,
                    next_attempt_at = NULL,
                    updated_at = now()
                WHERE id = $1
                """,
                claim.job_id,
                error_code,
                safe_msg,
            )
            return "failed"

    @staticmethod
    async def cancel_job_if_claimed(
        pool: asyncpg.Pool,
        *,
        claim: JobClaim,
        error_code: str,
        error_message: str,
    ) -> bool:
        safe_msg = sanitize_error_message(error_message)
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE post_call_jobs
                SET status = 'cancelled',
                    completed_at = now(),
                    error_code = $4,
                    error_message = $5,
                    lease_owner = NULL,
                    lease_until = NULL,
                    next_attempt_at = NULL,
                    updated_at = now()
                WHERE id = $1
                  AND status = 'running'
                  AND lease_owner = $2
                  AND lease_generation = $3
                RETURNING id
                """,
                claim.job_id,
                claim.lease_owner,
                claim.lease_generation,
                error_code,
                safe_msg,
            )
            return row is not None

    @staticmethod
    async def recover_expired_leases(
        pool: asyncpg.Pool,
        *,
        batch_size: int,
        work_exchange: str,
        work_routing_key: str,
        retry_base_seconds: float,
        retry_max_seconds: float,
    ) -> tuple[int, int]:
        """Recover expired running post_call_jobs. Returns (retried_count, failed_count)."""
        retried = 0
        failed = 0
        async with pool.acquire() as conn, conn.transaction():
            rows = await conn.fetch(
                """
                SELECT j.id, j.session_id, j.task_type, j.attempt, j.max_attempts,
                       j.last_event_id,
                       o.correlation_id
                FROM post_call_jobs AS j
                LEFT JOIN outbox_events AS o ON o.id = j.last_event_id
                WHERE j.status = 'running'
                  AND j.lease_until <= clock_timestamp()
                ORDER BY j.lease_until ASC
                LIMIT $1
                FOR UPDATE OF j SKIP LOCKED
                """,
                batch_size,
            )
            for row in rows:
                job_id: UUID = row["id"]
                session_id: UUID = row["session_id"]
                task_type = TaskType(row["task_type"])
                attempt = int(row["attempt"])
                max_attempts = int(row["max_attempts"])
                correlation_id: UUID = row["correlation_id"] or uuid4()

                if attempt < max_attempts:
                    next_attempt = attempt + 1
                    delay = compute_retry_delay_seconds(
                        attempt,
                        base_seconds=retry_base_seconds,
                        max_seconds=retry_max_seconds,
                    )
                    available_at = datetime.now(UTC) + timedelta(seconds=delay)
                    event_id = uuid4()
                    envelope = _build_task_payload(
                        job_id=job_id,
                        session_id=session_id,
                        task_type=task_type,
                        attempt=next_attempt,
                    )
                    await conn.execute(
                        """
                        INSERT INTO outbox_events (
                            id, event_type, aggregate_id, correlation_id,
                            deduplication_key, exchange_name, routing_key, payload, available_at
                        )
                        VALUES ($1, 'recall.task', $2, $3, $4, $5, $6, $7::jsonb, $8)
                        """,
                        event_id,
                        job_id,
                        correlation_id,
                        envelope["deduplication_key"],
                        work_exchange,
                        work_routing_key,
                        json.dumps(envelope),
                        available_at,
                    )
                    await conn.execute(
                        """
                        UPDATE post_call_jobs
                        SET status = 'retry_wait',
                            attempt = $2,
                            next_attempt_at = $3,
                            last_event_id = $4,
                            lease_generation = lease_generation + 1,
                            lease_owner = NULL,
                            lease_until = NULL,
                            error_code = 'LEASE_EXPIRED',
                            error_message = 'Worker lease expired before completion',
                            updated_at = now()
                        WHERE id = $1
                        """,
                        job_id,
                        next_attempt,
                        available_at,
                        event_id,
                    )
                    retried += 1
                else:
                    await conn.execute(
                        """
                        UPDATE post_call_jobs
                        SET status = 'failed',
                            failed_at = now(),
                            completed_at = now(),
                            lease_generation = lease_generation + 1,
                            lease_owner = NULL,
                            lease_until = NULL,
                            next_attempt_at = NULL,
                            error_code = 'LEASE_EXPIRED',
                            error_message = 'Worker lease expired after final attempt',
                            updated_at = now()
                        WHERE id = $1
                        """,
                        job_id,
                    )
                    failed += 1
        return retried, failed
