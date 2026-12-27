"""PostgreSQL reads/writes for study_report (conversation_synthesis)."""

from __future__ import annotations

import json
from uuid import UUID

import asyncpg

from src.database.pool import DbConnection
from src.service.llm import TokenUsageRecord
from src.worker.error import LeaseLostError
from src.worker.execution.repository import (
    complete_job_on_conn,
    record_usage_event_on_conn,
    verify_job_lease_on_conn,
)
from src.worker.schema import JobClaim
from src.worker.tasks.study_report.schema import SourceReference, StudyReportOutput


class StudyReportRepository:
    """Validates cited source editions and commits reports without clobbering edited titles."""

    @staticmethod
    async def load_valid_source_editions(
        conn: DbConnection,
        *,
        workspace_id: UUID,
        candidates: list[tuple[UUID, int]],
    ) -> set[tuple[UUID, int]]:
        """Return the subset of (source_id, version) pairs that exist and are not deleted."""
        if not candidates:
            return set()
        unique_ids = list({cid for cid, _ in candidates})
        rows = await conn.fetch(
            """
            SELECT s.id AS source_id, sv.version
            FROM sources AS s
            JOIN source_versions AS sv
              ON sv.workspace_id = s.workspace_id AND sv.source_id = s.id
            WHERE s.workspace_id = $1
              AND s.deleted_at IS NULL
              AND s.id = ANY($2::uuid[])
            """,
            workspace_id,
            unique_ids,
        )
        available = {(row["source_id"], int(row["version"])) for row in rows}
        return {pair for pair in candidates if pair in available}

    @staticmethod
    async def commit_report(
        pool: asyncpg.Pool,
        *,
        claim: JobClaim,
        report: StudyReportOutput,
        verified_refs: list[SourceReference],
        usages: list[TokenUsageRecord],
    ) -> bool:
        """Persist report, conditionally set title (title_edited_at IS NULL), and complete job.

        Returns True if the synthesized title was applied, False if a learner edit won.
        """
        async with pool.acquire() as conn, conn.transaction():
            if not await verify_job_lease_on_conn(conn, claim):
                raise LeaseLostError("Lease lost before committing study report")

            # Lock the session row before checking title_edited_at to prevent rename races.
            title_row = await conn.fetchrow(
                """
                UPDATE sessions
                SET title = $2,
                    updated_at = now()
                WHERE id = $1
                  AND title_edited_at IS NULL
                RETURNING id
                """,
                claim.session_id,
                report.title,
            )
            title_updated = title_row is not None

            refs_json = json.dumps([ref.to_json_dict() for ref in verified_refs])
            await conn.execute(
                """
                INSERT INTO session_artifacts (
                    session_id, description, summary, key_points, detailed_notes_md,
                    unresolved_questions, revision_topics, next_topics, source_references,
                    updated_at
                )
                VALUES (
                    $1, $2, $3, $4::jsonb, $5,
                    $6::jsonb, $7::jsonb, $8::jsonb, $9::jsonb,
                    now()
                )
                ON CONFLICT (session_id) DO UPDATE
                SET description = EXCLUDED.description,
                    summary = EXCLUDED.summary,
                    key_points = EXCLUDED.key_points,
                    detailed_notes_md = EXCLUDED.detailed_notes_md,
                    unresolved_questions = EXCLUDED.unresolved_questions,
                    revision_topics = EXCLUDED.revision_topics,
                    next_topics = EXCLUDED.next_topics,
                    source_references = EXCLUDED.source_references,
                    updated_at = now()
                """,
                claim.session_id,
                report.description,
                report.summary,
                json.dumps(report.key_points),
                report.detailed_notes_md,
                json.dumps(report.unresolved_questions),
                json.dumps(report.revision_topics),
                json.dumps(report.next_topics),
                refs_json,
            )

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
                raise LeaseLostError("Lease lost while completing conversation_synthesis job")
            return title_updated
