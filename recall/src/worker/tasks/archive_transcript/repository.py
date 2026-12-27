"""PostgreSQL writes for verified transcript archives."""

from __future__ import annotations

import asyncpg

from src.worker.error import LeaseLostError, PermanentTaskError
from src.worker.execution.repository import (
    complete_job_on_conn,
    record_usage_event_on_conn,
    verify_job_lease_on_conn,
)
from src.worker.schema import JobClaim


class ArchiveTranscriptRepository:
    """Commits verified archive metadata and job completion in one transaction."""

    @staticmethod
    async def commit_archive(
        pool: asyncpg.Pool,
        *,
        claim: JobClaim,
        object_key: str,
        object_version: str | None,
        format_version: int,
        size_bytes: int,
        checksum: str,
        turn_count: int,
        uploaded_new: bool,
    ) -> None:
        async with pool.acquire() as conn, conn.transaction():
            if not await verify_job_lease_on_conn(conn, claim):
                raise LeaseLostError("Lease lost before committing transcript archive")

            existing = await conn.fetchrow(
                "SELECT object_key, checksum, turn_count FROM transcripts WHERE session_id = $1",
                claim.session_id,
            )
            if existing is None:
                await conn.execute(
                    """
                    INSERT INTO transcripts (
                        session_id, object_key, object_version,
                        format_version, size_bytes, checksum, turn_count
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7)
                    """,
                    claim.session_id,
                    object_key,
                    object_version,
                    format_version,
                    size_bytes,
                    checksum,
                    turn_count,
                )
            elif (
                existing["object_key"] != object_key
                or existing["checksum"] != checksum
                or int(existing["turn_count"]) != turn_count
            ):
                raise PermanentTaskError(
                    "ARCHIVE_CONFLICT",
                    "Existing archive row conflicts with verified export",
                )

            if uploaded_new:
                await record_usage_event_on_conn(
                    conn,
                    user_id=claim.user_id,
                    workspace_id=claim.workspace_id,
                    session_id=claim.session_id,
                    deduplication_key=f"recall:archive:{claim.session_id}:{checksum}",
                    usage_type="storage",
                    unit="bytes",
                    quantity=size_bytes,
                    provider="s3",
                )

            if not await complete_job_on_conn(conn, claim):
                raise LeaseLostError("Lease lost while completing archive_transcript job")
