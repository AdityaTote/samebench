"""Optimistic revision-guarded persistence for Markdown teaching memory."""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import UUID

import asyncpg

from src.database.pool import DbConnection
from src.service.llm import TokenUsageRecord
from src.worker.error import LeaseLostError, MemoryConflictError
from src.worker.execution.repository import (
    complete_job_on_conn,
    record_usage_event_on_conn,
    verify_job_lease_on_conn,
)
from src.worker.schema import JobClaim


@dataclass(frozen=True, slots=True)
class MemorySnapshot:
    """Latest committed memory documents and optimistic revisions."""

    workspace_exists: bool
    workspace_revision: int
    learning_state_md: str
    notes_md: str
    profile_exists: bool
    profile_revision: int
    profile_memory_md: str
    explicit_preferences: dict[str, object]
    session_state_md: str


class LearningAnalysisRepository:
    """Loads fresh memory snapshots and commits guarded patches atomically with completion."""

    @staticmethod
    async def load_memory_snapshot(
        conn: DbConnection,
        *,
        user_id: UUID,
        workspace_id: UUID,
        session_id: UUID,
    ) -> MemorySnapshot:
        wm = await conn.fetchrow(
            """
            SELECT revision, learning_state_md, notes_md
            FROM workspace_memory
            WHERE workspace_id = $1
            """,
            workspace_id,
        )
        up = await conn.fetchrow(
            """
            SELECT memory_revision, memory_md, preferences
            FROM user_profiles
            WHERE user_id = $1
            """,
            user_id,
        )
        sm = await conn.fetchval(
            "SELECT state_md FROM session_memory WHERE session_id = $1",
            session_id,
        )
        raw_prefs = up["preferences"] if up is not None else {}
        if isinstance(raw_prefs, str):
            prefs = json.loads(raw_prefs)
        elif isinstance(raw_prefs, dict):
            prefs = raw_prefs
        else:
            prefs = {}
        return MemorySnapshot(
            workspace_exists=wm is not None,
            workspace_revision=int(wm["revision"]) if wm is not None else 0,
            learning_state_md=str(wm["learning_state_md"]) if wm is not None else "",
            notes_md=str(wm["notes_md"]) if wm is not None else "",
            profile_exists=up is not None,
            profile_revision=int(up["memory_revision"]) if up is not None else 0,
            profile_memory_md=str(up["memory_md"]) if up is not None else "",
            explicit_preferences=prefs,
            session_state_md=str(sm) if sm is not None else "",
        )

    @staticmethod
    async def commit_memory_patch(
        pool: asyncpg.Pool,
        *,
        claim: JobClaim,
        snapshot: MemorySnapshot,
        new_learning_state_md: str | None,
        new_notes_md: str | None,
        new_profile_memory_md: str | None,
        usages: list[TokenUsageRecord],
    ) -> None:
        """Apply guarded workspace/profile updates and complete the job in one transaction."""
        async with pool.acquire() as conn, conn.transaction():
            if not await verify_job_lease_on_conn(conn, claim):
                raise LeaseLostError("Lease lost before committing learning analysis")

            if new_learning_state_md is not None or new_notes_md is not None:
                target_learning = (
                    new_learning_state_md
                    if new_learning_state_md is not None
                    else snapshot.learning_state_md
                )
                target_notes = new_notes_md if new_notes_md is not None else snapshot.notes_md
                if snapshot.workspace_exists:
                    updated = await conn.fetchval(
                        """
                        UPDATE workspace_memory AS m
                        SET learning_state_md = $3::text,
                            notes_md = $4::text,
                            revision = m.revision + 1,
                            updated_at = now()
                        FROM workspaces AS w
                        WHERE m.workspace_id = $1
                          AND m.revision = $2
                          AND w.id = m.workspace_id
                          AND w.user_id = $5
                          AND w.deleted_at IS NULL
                        RETURNING m.revision
                        """,
                        claim.workspace_id,
                        snapshot.workspace_revision,
                        target_learning,
                        target_notes,
                        claim.user_id,
                    )
                    if updated is None:
                        raise MemoryConflictError("workspace_memory")
                else:
                    inserted = await conn.fetchval(
                        """
                        INSERT INTO workspace_memory (
                            workspace_id, learning_state_md, notes_md, revision, updated_at
                        )
                        SELECT w.id, $2::text, $3::text, 1, now()
                        FROM workspaces AS w
                        WHERE w.id = $1 AND w.user_id = $4 AND w.deleted_at IS NULL
                        ON CONFLICT (workspace_id) DO NOTHING
                        RETURNING revision
                        """,
                        claim.workspace_id,
                        target_learning,
                        target_notes,
                        claim.user_id,
                    )
                    if inserted is None:
                        raise MemoryConflictError("workspace_memory")

            if new_profile_memory_md is not None:
                if snapshot.profile_exists:
                    updated_prof = await conn.fetchval(
                        """
                        UPDATE user_profiles
                        SET memory_md = $3::text,
                            memory_revision = memory_revision + 1,
                            updated_at = now()
                        WHERE user_id = $1
                          AND memory_revision = $2
                        RETURNING memory_revision
                        """,
                        claim.user_id,
                        snapshot.profile_revision,
                        new_profile_memory_md,
                    )
                    if updated_prof is None:
                        raise MemoryConflictError("user_profiles")
                else:
                    inserted_prof = await conn.fetchval(
                        """
                        INSERT INTO user_profiles (
                            user_id, memory_md, memory_revision, updated_at
                        )
                        VALUES ($1, $2::text, 1, now())
                        ON CONFLICT (user_id) DO NOTHING
                        RETURNING memory_revision
                        """,
                        claim.user_id,
                        new_profile_memory_md,
                    )
                    if inserted_prof is None:
                        raise MemoryConflictError("user_profiles")

            for usage in usages:
                base_key = f"recall:{claim.job_id}:a{claim.attempt}:c{usage.call_index}"
                await record_usage_event_on_conn(
                    conn,
                    user_id=claim.user_id,
                    workspace_id=claim.workspace_id,
                    session_id=claim.session_id,
                    deduplication_key=f"{base_key}:llm_input",
                    usage_type="llm_input",
                    unit="tokens",
                    quantity=usage.input_tokens,
                    provider=usage.provider,
                    model=usage.model,
                )
                await record_usage_event_on_conn(
                    conn,
                    user_id=claim.user_id,
                    workspace_id=claim.workspace_id,
                    session_id=claim.session_id,
                    deduplication_key=f"{base_key}:llm_output",
                    usage_type="llm_output",
                    unit="tokens",
                    quantity=usage.output_tokens,
                    provider=usage.provider,
                    model=usage.model,
                )

            if not await complete_job_on_conn(conn, claim):
                raise LeaseLostError("Lease lost while completing learning_analysis job")
