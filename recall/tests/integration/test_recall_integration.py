"""Integration tests against real PostgreSQL, RabbitMQ, and S3 (VersityGW).

LLM responses use a deterministic fixture double; all database, broker, outbox,
lease fencing, S3 conditional upload/read-back, and Desk-compatible metadata writes
exercise the real dependencies.

Run from recall/:
    RECALL_INTEGRATION=1 uv run pytest -m integration -v
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import aioboto3
import asyncpg
import pytest
from pydantic import SecretStr

from src.api.dependency import AppRuntime
from src.api.middleware import NoStoreMiddleware
from src.api.modules.router import api_router
from src.config import Settings
from src.core.llm import LLMResult
from src.core.rabbitmq import RabbitMQClient
from src.core.storage import S3StorageClient
from src.observability.metrics import RecallMetrics
from src.service.llm import LLMService
from src.worker.delivery.handler import DeliveryHandler
from src.worker.delivery.outbox import RecallOutboxRelay
from src.worker.delivery.reaper import LeaseReaper
from src.worker.error import LeaseLostError, MemoryConflictError
from src.worker.execution.service import RecallWorkerService
from src.worker.main import RecallWorker
from src.worker.schema import TaskType
from src.worker.tasks.archive_transcript.service import ArchiveTranscriptService
from src.worker.tasks.learning_analysis.repository import LearningAnalysisRepository
from src.worker.tasks.learning_analysis.service import LearningAnalysisService
from src.worker.tasks.study_report.service import StudyReportService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("RECALL_INTEGRATION") != "1",
        reason="Set RECALL_INTEGRATION=1 with Compose dependencies running.",
    ),
]


class FixtureLLM:
    """Fixture-only LLM double returning deterministic synthesis and analysis JSON."""

    def __init__(self, *, source_id: UUID, fail_analysis: bool = False) -> None:
        self._source_id = source_id
        self._fail_analysis = fail_analysis
        self.calls = 0
        self.dialogues: dict[str, str] = {}

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_content: str,
        model: str,
        temperature: float,
        reasoning_effort: str | None,
        max_tokens: int,
    ) -> LLMResult:
        self.calls += 1
        if "study report synthesizer" in system_prompt:
            self.dialogues["synthesis"] = user_content
            body = {
                "title": "Cache-aside and stale reads",
                "description": "A concise recap of stale reads.",
                "summary": "We traced why a cached ₹100 price survived a DB update to ₹120.",
                "key_points": ["TTL leaves a stale-read window."],
                "detailed_notes_md": "Invalidate the cache key after writes.",
                "unresolved_questions": ["Can a delayed reader restore the old value?"],
                "revision_topics": ["Cache invalidation"],
                "next_topics": ["Concurrent writes"],
                "source_references": [
                    {"source_id": str(self._source_id), "version": 1, "page": 4},
                    {"source_id": str(uuid4()), "version": 1, "page": 99},  # hallucinated
                ],
            }
        else:
            self.dialogues["analysis"] = user_content
            if self._fail_analysis:
                from src.worker.error import PermanentTaskError

                raise PermanentTaskError("LLM_FIXTURE_FAILURE", "Simulated terminal failure")
            body = {
                "topic": "Cache-aside",
                "demonstrated": [
                    {
                        "statement": "Explained why stale ₹100 remained after DB write.",
                        "evidence_turns": [1],
                    }
                ],
                "open_questions": [
                    {"statement": "Delayed reader write-back race.", "evidence_turns": [2]}
                ],
                "corrected_misconceptions": [],
                "teaching_observations": [
                    {"statement": "Try a two-request timeline next.", "evidence_turns": [1]}
                ],
                "profile_preferences": [
                    {"statement": "Give wait time before hints.", "evidence_turns": [1]}
                ],
            }
        return LLMResult(
            content=json.dumps(body),
            provider="fixture",
            model=model,
            input_tokens=120,
            output_tokens=80,
        )


def _settings() -> Settings:
    return Settings(  # pyright: ignore[reportCallIssue]
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql://samebench:samebench_dev@127.0.0.1:5432/samebench"
        ),
        rabbitmq_uri=os.environ.get(
            "RABBITMQ_URI", "amqp://samebench:samebench_dev@127.0.0.1:5672/"
        ),
        aws_access_key=SecretStr(os.environ.get("AWS_ACCESS_KEY", "samebench")),
        aws_secret_key=SecretStr(os.environ.get("AWS_SECRET_KEY", "samebench_dev_secret")),
        aws_s3_bucket_name=os.environ.get("AWS_S3_BUCKET_NAME", "samebench-private"),
        aws_s3_endpoint=os.environ.get("AWS_S3_ENDPOINT", "http://127.0.0.1:9000"),
        aws_s3_use_path_style=True,
        worker_id=f"recall-it-{uuid4().hex[:8]}",
    )


async def _ensure_bucket(settings: Settings) -> None:
    session = aioboto3.Session()
    async with cast(
        Any,
        session.client(
            "s3",
            endpoint_url=settings.aws_s3_endpoint,
            region_name=settings.aws_region,
            aws_access_key_id=settings.aws_access_key.get_secret_value(),
            aws_secret_access_key=settings.aws_secret_key.get_secret_value(),
        ),
    ) as client:
        try:
            await client.head_bucket(Bucket=settings.aws_s3_bucket_name)
        except Exception:
            await client.create_bucket(Bucket=settings.aws_s3_bucket_name)


async def _seed_ended_session(
    pool: asyncpg.Pool,
    *,
    turns: list[tuple[int, str, str, bool, list[dict[str, object]]]],
    edited_title: str | None = None,
) -> tuple[UUID, UUID, UUID, UUID]:
    user_id = uuid4()
    workspace_id = uuid4()
    source_id = uuid4()
    session_id = uuid4()
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(
            "INSERT INTO users (id, email, status) VALUES ($1, $2, 'active')",
            user_id,
            f"recall-it-{user_id.hex[:8]}@example.test",
        )
        await conn.execute(
            "INSERT INTO user_profiles (user_id, preferred_language) VALUES ($1, 'en')",
            user_id,
        )
        await conn.execute(
            "INSERT INTO user_entitlements (user_id, access_mode) VALUES ($1, 'free')",
            user_id,
        )
        await conn.execute(
            "INSERT INTO workspaces (id, user_id, title) VALUES ($1, $2, 'Caching')",
            workspace_id,
            user_id,
        )
        await conn.execute(
            """
            INSERT INTO sources (id, workspace_id, title, target_version, active_version)
            VALUES ($1, $2, 'Cache basics', 1, NULL)
            """,
            source_id,
            workspace_id,
        )
        await conn.execute(
            """
            INSERT INTO source_versions (
                workspace_id, source_id, version, input_kind, inline_text,
                content_type, status, embedding_profile, ready_at
            )
            VALUES (
                $1, $2, 1, 'paste', 'Cache aside basics', 'text', 'ready',
                'gemini-embedding-2:768:search:v1', now()
            )
            """,
            workspace_id,
            source_id,
        )
        await conn.execute(
            "UPDATE sources SET active_version = 1 WHERE id = $1",
            source_id,
        )
        await conn.execute(
            """
            INSERT INTO sessions (id, user_id, workspace_id, status)
            VALUES ($1, $2, $3, 'created')
            """,
            session_id,
            user_id,
            workspace_id,
        )
        await conn.execute(
            """
            UPDATE sessions
            SET status = 'connecting',
                setup_expires_at = now() + interval '60 seconds',
                grant_id = $2,
                grant_expires_at = now() + interval '60 seconds'
            WHERE id = $1
            """,
            session_id,
            uuid4(),
        )
        await conn.execute(
            """
            UPDATE sessions
            SET status = 'active', started_at = now() - interval '30 seconds'
            WHERE id = $1
            """,
            session_id,
        )
        await conn.execute(
            """
            UPDATE sessions
            SET status = 'ended',
                ended_at = now(),
                duration_seconds = 30,
                title = $2::text,
                title_edited_at = CASE WHEN $2::text IS NOT NULL THEN now() ELSE NULL END
            WHERE id = $1
            """,
            session_id,
            edited_title,
        )
        for seq, speaker, content, is_final, citations in turns:
            await conn.execute(
                """
                INSERT INTO transcript_turns (
                    session_id, sequence_no, speaker, content,
                    start_ms, end_ms, interrupted, is_final, citations
                )
                VALUES ($1, $2, $3, $4, $5, $6, false, $7, $8::jsonb)
                """,
                session_id,
                seq,
                speaker,
                content,
                seq * 1000,
                seq * 1000 + 800,
                is_final,
                json.dumps(citations),
            )
    return user_id, workspace_id, source_id, session_id


async def _cleanup_user(pool: asyncpg.Pool, user_id: UUID) -> None:
    async with pool.acquire() as conn, conn.transaction():
        session_ids = [
            r["id"] for r in await conn.fetch("SELECT id FROM sessions WHERE user_id = $1", user_id)
        ]
        job_ids = (
            [
                r["id"]
                for r in await conn.fetch(
                    "SELECT id FROM post_call_jobs WHERE session_id = ANY($1::uuid[])",
                    session_ids,
                )
            ]
            if session_ids
            else []
        )
        if job_ids:
            await conn.execute(
                "DELETE FROM outbox_events WHERE aggregate_id = ANY($1::uuid[])", job_ids
            )
        await conn.execute("DELETE FROM usage_events WHERE user_id = $1", user_id)
        if session_ids:
            await conn.execute(
                "DELETE FROM session_artifacts WHERE session_id = ANY($1::uuid[])", session_ids
            )
            await conn.execute(
                "DELETE FROM transcripts WHERE session_id = ANY($1::uuid[])", session_ids
            )
            await conn.execute(
                "DELETE FROM post_call_jobs WHERE session_id = ANY($1::uuid[])", session_ids
            )
            await conn.execute(
                "DELETE FROM transcript_turns WHERE session_id = ANY($1::uuid[])", session_ids
            )
            await conn.execute(
                "DELETE FROM session_memory WHERE session_id = ANY($1::uuid[])", session_ids
            )
        await conn.execute(
            "UPDATE user_entitlements SET active_session_id = NULL WHERE user_id = $1", user_id
        )
        await conn.execute("DELETE FROM sessions WHERE user_id = $1", user_id)
        ws_ids = [
            r["id"]
            for r in await conn.fetch("SELECT id FROM workspaces WHERE user_id = $1", user_id)
        ]
        if ws_ids:
            await conn.execute(
                "DELETE FROM workspace_memory WHERE workspace_id = ANY($1::uuid[])", ws_ids
            )
            await conn.execute(
                "UPDATE sources SET active_version = NULL WHERE workspace_id = ANY($1::uuid[])",
                ws_ids,
            )
            await conn.execute(
                "DELETE FROM source_versions WHERE workspace_id = ANY($1::uuid[])", ws_ids
            )
            await conn.execute("DELETE FROM sources WHERE workspace_id = ANY($1::uuid[])", ws_ids)
        await conn.execute("DELETE FROM workspaces WHERE user_id = $1", user_id)
        await conn.execute("DELETE FROM user_entitlements WHERE user_id = $1", user_id)
        await conn.execute("DELETE FROM user_profiles WHERE user_id = $1", user_id)
        await conn.execute("DELETE FROM users WHERE id = $1", user_id)


async def test_recall_end_to_end_and_partial_recovery() -> None:
    settings = _settings()
    await _ensure_bucket(settings)
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    rabbit = RabbitMQClient(settings)
    await rabbit.connect()
    storage = S3StorageClient(settings)
    metrics = RecallMetrics()
    users_to_clean: list[UUID] = []

    try:
        # 1. Eligible session with learner-edited title preserved across synthesis.
        uid, wid, src_id, sid = await _seed_ended_session(
            pool,
            turns=[
                (
                    1,
                    "user",
                    "If DB updates to 120, cache still serves 100. "
                    "Please give me time before hints.",
                    True,
                    [{"source_id": str(src_id_placeholder := uuid4()), "version": 1, "page": 4}],
                ),
                (
                    2,
                    "agent",
                    "Right, until invalidation or TTL expires.",
                    True,
                    [],
                ),
            ],
            edited_title="My custom title",
        )
        # Update citation to the real seeded source_id.
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE transcript_turns
                SET citations = $2::jsonb
                WHERE session_id = $1 AND sequence_no = 1
                """,
                sid,
                json.dumps([{"source_id": str(src_id), "version": 1, "page": 4}]),
            )
        del src_id_placeholder
        users_to_clean.append(uid)

        model = FixtureLLM(source_id=src_id)
        llm_service = LLMService(client=model, settings=settings)
        worker_svc = RecallWorkerService(
            settings=settings,
            pool=pool,
            metrics=metrics,
            handlers={
                TaskType.ARCHIVE_TRANSCRIPT: ArchiveTranscriptService(
                    settings=settings, pool=pool, storage=storage, metrics=metrics
                ).run,
                TaskType.CONVERSATION_SYNTHESIS: StudyReportService(
                    settings=settings, pool=pool, llm_service=llm_service, metrics=metrics
                ).run,
                TaskType.LEARNING_ANALYSIS: LearningAnalysisService(
                    settings=settings, pool=pool, llm_service=llm_service, metrics=metrics
                ).run,
            },
            storage_semaphore=asyncio.Semaphore(2),
            llm_semaphore=asyncio.Semaphore(2),
        )
        delivery = DeliveryHandler(settings=settings, pool=pool, service=worker_svc)

        # Duplicate completion deliveries schedule exactly 3 jobs.
        corr_id = uuid4()
        comp_body = json.dumps(
            {
                "event_type": "session.completed",
                "aggregate_id": str(sid),
                "deduplication_key": f"session.completed:{sid}",
                "payload": {"version": 1, "session_id": str(sid)},
            }
        ).encode("utf-8")
        assert (
            await delivery.handle_completion_delivery(
                body=comp_body, message_id=str(uuid4()), correlation_id=str(corr_id)
            )
            == "scheduled"
        )
        assert (
            await delivery.handle_completion_delivery(
                body=comp_body, message_id=str(uuid4()), correlation_id=str(corr_id)
            )
            == "skipped_duplicate"
        )

        async with pool.acquire() as conn:
            job_rows = await conn.fetch(
                """
                SELECT j.id, j.task_type, j.last_event_id, o.payload
                FROM post_call_jobs AS j
                JOIN outbox_events AS o ON o.id = j.last_event_id
                WHERE j.session_id = $1
                """,
                sid,
            )
            assert len(job_rows) == 3

        # Scoped outbox relay publishes our 3 task events with confirms.
        relay = RecallOutboxRelay(settings=settings, pool=pool, rabbit=rabbit)
        published = await relay.dispatch_once()
        assert published >= 3

        # Run all 3 tasks independently and verify durable results.
        for row in job_rows:
            payload_bytes = (
                row["payload"].encode("utf-8")
                if isinstance(row["payload"], str)
                else json.dumps(row["payload"]).encode("utf-8")
            )
            outcome = await delivery.handle_task_delivery(
                body=payload_bytes,
                message_id=str(row["last_event_id"]),
                correlation_id=str(corr_id),
            )
            assert outcome == "completed"
            # Duplicate redelivery skips cleanly without re-running handler.
            dup = await delivery.handle_task_delivery(
                body=payload_bytes,
                message_id=str(row["last_event_id"]),
                correlation_id=str(corr_id),
            )
            assert dup == "skipped_stale"

        assert set(model.dialogues) == {"synthesis", "analysis"}
        for dialogue in model.dialogues.values():
            assert "[T1 user" in dialogue and "If DB updates to 120" in dialogue
            assert (
                "[T2 agent" in dialogue and "Right, until invalidation or TTL expires." in dialogue
            )

        async with pool.acquire() as conn:
            archive = await conn.fetchrow("SELECT * FROM transcripts WHERE session_id = $1", sid)
            assert archive is not None and int(archive["turn_count"]) == 2
            sess = await conn.fetchrow("SELECT title FROM sessions WHERE id = $1", sid)
            assert sess["title"] == "My custom title"
            art = await conn.fetchrow(
                "SELECT source_references FROM session_artifacts WHERE session_id = $1", sid
            )
            refs = (
                json.loads(art["source_references"])
                if isinstance(art["source_references"], str)
                else art["source_references"]
            )
            # Hallucinated source_id dropped; valid cited edition preserved.
            assert len(refs) == 1 and refs[0]["source_id"] == str(src_id)
            wm = await conn.fetchrow(
                """
                SELECT learning_state_md, notes_md, revision
                FROM workspace_memory WHERE workspace_id = $1
                """,
                wid,
            )
            assert wm is not None and int(wm["revision"]) == 1
            assert "Cache-aside" in wm["learning_state_md"]
            assert "two-request timeline" in wm["notes_md"]
            prof = await conn.fetchrow(
                "SELECT memory_md, memory_revision FROM user_profiles WHERE user_id = $1", uid
            )
            assert int(prof["memory_revision"]) == 1
            assert "wait time" in prof["memory_md"]

        archived = await storage.get_object(
            key=archive["object_key"], max_bytes=archive["size_bytes"]
        )
        turns = json.loads(archived.body)["turns"]
        assert [(turn["sequence_no"], turn["speaker"]) for turn in turns] == [
            (1, "user"),
            (2, "agent"),
        ]
        assert turns[1]["content"] == "Right, until invalidation or TTL expires."

        # 2. Empty session skipped; unresolved turns flagged.
        uid_empty, _, _, sid_empty = await _seed_ended_session(pool, turns=[])
        users_to_clean.append(uid_empty)
        empty_body = json.dumps(
            {
                "event_type": "session.completed",
                "aggregate_id": str(sid_empty),
                "deduplication_key": f"session.completed:{sid_empty}",
                "payload": {"version": 1, "session_id": str(sid_empty)},
            }
        ).encode("utf-8")
        assert (
            await delivery.handle_completion_delivery(
                body=empty_body, message_id=str(uuid4()), correlation_id=None
            )
            == "skipped_ineligible"
        )

        uid_unres, _, _, sid_unres = await _seed_ended_session(
            pool,
            turns=[(1, "user", "Half spoken turn", False, [])],
        )
        users_to_clean.append(uid_unres)
        unres_body = json.dumps(
            {
                "event_type": "session.completed",
                "aggregate_id": str(sid_unres),
                "deduplication_key": f"session.completed:{sid_unres}",
                "payload": {"version": 1, "session_id": str(sid_unres)},
            }
        ).encode("utf-8")
        assert (
            await delivery.handle_completion_delivery(
                body=unres_body, message_id=str(uuid4()), correlation_id=None
            )
            == "flagged_unresolved"
        )

        # 3. Isolated failure: analysis fails permanently while report still completes.
        uid_part, _, src_part, sid_part = await _seed_ended_session(
            pool,
            turns=[
                (1, "user", "I think cache expiry is safer than deleting keys.", True, []),
                (2, "agent", "Deletes avoid stale windows when writes finish.", True, []),
            ],
        )
        users_to_clean.append(uid_part)
        partial_llm_service = LLMService(
            client=FixtureLLM(source_id=src_part, fail_analysis=True),
            settings=settings,
        )
        partial_svc = RecallWorkerService(
            settings=settings,
            pool=pool,
            metrics=metrics,
            handlers={
                TaskType.ARCHIVE_TRANSCRIPT: ArchiveTranscriptService(
                    settings=settings, pool=pool, storage=storage, metrics=metrics
                ).run,
                TaskType.CONVERSATION_SYNTHESIS: StudyReportService(
                    settings=settings,
                    pool=pool,
                    llm_service=partial_llm_service,
                    metrics=metrics,
                ).run,
                TaskType.LEARNING_ANALYSIS: LearningAnalysisService(
                    settings=settings,
                    pool=pool,
                    llm_service=partial_llm_service,
                    metrics=metrics,
                ).run,
            },
            storage_semaphore=asyncio.Semaphore(2),
            llm_semaphore=asyncio.Semaphore(2),
        )
        partial_delivery = DeliveryHandler(settings=settings, pool=pool, service=partial_svc)
        part_comp = json.dumps(
            {
                "event_type": "session.completed",
                "aggregate_id": str(sid_part),
                "deduplication_key": f"session.completed:{sid_part}",
                "payload": {"version": 1, "session_id": str(sid_part)},
            }
        ).encode("utf-8")
        assert (
            await partial_delivery.handle_completion_delivery(
                body=part_comp, message_id=str(uuid4()), correlation_id=None
            )
            == "scheduled"
        )
        async with pool.acquire() as conn:
            part_jobs = await conn.fetch(
                """
                SELECT j.task_type, j.last_event_id, o.payload
                FROM post_call_jobs AS j
                JOIN outbox_events AS o ON o.id = j.last_event_id
                WHERE j.session_id = $1
                """,
                sid_part,
            )
        outcomes = {}
        for row in part_jobs:
            pbytes = (
                row["payload"].encode("utf-8")
                if isinstance(row["payload"], str)
                else json.dumps(row["payload"]).encode("utf-8")
            )
            outcomes[row["task_type"]] = await partial_delivery.handle_task_delivery(
                body=pbytes,
                message_id=str(row["last_event_id"]),
                correlation_id=None,
            )
        assert outcomes["archive_transcript"] == "completed"
        assert outcomes["conversation_synthesis"] == "completed"
        assert outcomes["learning_analysis"] == "failed"

        async with pool.acquire() as conn:
            # Synthesized title applied because title_edited_at IS NULL.
            sess_part = await conn.fetchrow("SELECT title FROM sessions WHERE id = $1", sid_part)
            assert sess_part["title"] == "Cache-aside and stale reads"

            # Expired running lease recovery.
            reaped_job = await conn.fetchrow(
                """
                UPDATE post_call_jobs
                SET status = 'running',
                    attempt = 1,
                    lease_owner = 'crashed-worker',
                    lease_until = clock_timestamp() - interval '5 seconds',
                    failed_at = NULL,
                    completed_at = NULL
                WHERE session_id = $1 AND task_type = 'learning_analysis'
                RETURNING id, lease_generation
                """,
                sid_part,
            )
        reaper = LeaseReaper(settings=settings, pool=pool, metrics=metrics)
        retried, failed = await reaper.run_once()
        assert retried >= 1
        assert failed == 0
        async with pool.acquire() as conn:
            after = await conn.fetchrow(
                "SELECT status, attempt, lease_generation FROM post_call_jobs WHERE id = $1",
                reaped_job["id"],
            )
            assert after["status"] == "retry_wait"
            assert int(after["attempt"]) == 2
            assert int(after["lease_generation"]) > int(reaped_job["lease_generation"])

        # Optimistic memory conflict guard and stale lease fencing checks.
        async with pool.acquire() as conn:
            snap = await LearningAnalysisRepository.load_memory_snapshot(
                conn, user_id=uid, workspace_id=wid, session_id=sid
            )
            await conn.execute(
                "UPDATE workspace_memory SET revision = revision + 1 WHERE workspace_id = $1",
                wid,
            )
            from src.worker.schema import JobClaim

            now_utc = datetime.now(UTC)
            stale_claim = JobClaim(
                job_id=reaped_job["id"],
                session_id=sid_part,
                user_id=uid_part,
                workspace_id=wid,
                task_type=TaskType.LEARNING_ANALYSIS,
                attempt=2,
                max_attempts=4,
                lease_owner="other",
                lease_generation=99,
                lease_until=now_utc + timedelta(seconds=30),
                event_id=uuid4(),
                correlation_id=uuid4(),
                created_at=now_utc,
            )
            with pytest.raises(LeaseLostError):
                await LearningAnalysisRepository.commit_memory_patch(
                    pool,
                    claim=stale_claim,
                    snapshot=snap,
                    new_learning_state_md="stale",
                    new_notes_md=None,
                    new_profile_memory_md=None,
                    usages=[],
                )

            # With a valid active lease on the SAME owner/workspace, a bumped revision
            # triggers MemoryConflictError.
            live_owner = "conflict-check-worker"
            live_row = await conn.fetchrow(
                """
                UPDATE post_call_jobs
                SET status = 'running',
                    lease_owner = $2,
                    lease_generation = lease_generation + 1,
                    lease_until = clock_timestamp() + interval '60 seconds',
                    completed_at = NULL
                WHERE session_id = $1 AND task_type = 'learning_analysis'
                RETURNING id, attempt, max_attempts, lease_generation
                """,
                sid,
                live_owner,
            )
            live_claim = JobClaim(
                job_id=live_row["id"],
                session_id=sid,
                user_id=uid,
                workspace_id=wid,
                task_type=TaskType.LEARNING_ANALYSIS,
                attempt=int(live_row["attempt"]),
                max_attempts=int(live_row["max_attempts"]),
                lease_owner=live_owner,
                lease_generation=int(live_row["lease_generation"]),
                lease_until=now_utc + timedelta(seconds=60),
                event_id=uuid4(),
                correlation_id=uuid4(),
                created_at=now_utc,
            )
            with pytest.raises(MemoryConflictError):
                await LearningAnalysisRepository.commit_memory_patch(
                    pool,
                    claim=live_claim,
                    snapshot=snap,
                    new_learning_state_md="stale-revision",
                    new_notes_md=None,
                    new_profile_memory_md=None,
                    usages=[],
                )

    finally:
        for u in users_to_clean:
            await _cleanup_user(pool, u)
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM worker_failures "
                "WHERE worker = 'recall' AND failure_key LIKE 'unresolved-turns:%'"
            )
        await rabbit.close()
        await pool.close()


async def test_recall_worker_live_rabbitmq_and_ops() -> None:
    """Verify full RecallWorker runtime: RabbitMQ consumers -> outbox -> S3/DB -> ops HTTP."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    base = _settings()
    settings = base.model_copy(
        update={
            "worker_probe_token": SecretStr("live-probe-token"),
            "worker_metrics_token": SecretStr("live-metrics-token"),
            "outbox_poll_interval_seconds": 0.2,
            "readiness_check_interval_seconds": 0.5,
            "reaper_poll_interval_seconds": 5.0,
            "shutdown_drain_seconds": 5.0,
        }
    )
    await _ensure_bucket(settings)
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    rabbit = RabbitMQClient(settings)
    publisher = RabbitMQClient(settings)
    storage = S3StorageClient(settings)
    metrics = RecallMetrics()
    users_to_clean: list[UUID] = []

    try:
        uid, wid, src_id, sid = await _seed_ended_session(
            pool,
            turns=[
                (
                    1,
                    "user",
                    "When DB updates, stale cache survives until TTL expires or key is deleted.",
                    True,
                    [],
                ),
                (2, "agent", "Exact match—delete on write avoids the stale window.", True, []),
            ],
        )
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE transcript_turns
                SET citations = $2::jsonb
                WHERE session_id = $1 AND sequence_no = 1
                """,
                sid,
                json.dumps([{"source_id": str(src_id), "version": 1, "page": 4}]),
            )
        users_to_clean.append(uid)

        llm_service = LLMService(client=FixtureLLM(source_id=src_id), settings=settings)
        worker = RecallWorker(
            settings=settings,
            pool=pool,
            rabbit=rabbit,
            storage=storage,
            llm_service=llm_service,
            metrics=metrics,
        )

        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        app.add_middleware(NoStoreMiddleware)
        app.include_router(api_router)
        app.state.runtime = AppRuntime(
            settings=settings,
            metrics=metrics,
            get_readiness=worker.readiness,
            is_loop_healthy=worker.is_supervisor_healthy,
        )

        await worker.start()
        try:
            # Wait for supervisor to connect, declare bindings, start consumers, and mark ready.
            for _ in range(40):
                if worker.readiness().ready:
                    break
                await asyncio.sleep(0.1)
            assert worker.readiness().ready, f"Worker did not become ready: {worker.readiness()}"

            client = TestClient(app)
            assert client.get("/ready").status_code == 401
            assert (
                client.get(
                    "/health", headers={"Authorization": "Bearer live-probe-token"}
                ).status_code
                == 200
            )
            assert (
                client.get(
                    "/ready", headers={"Authorization": "Bearer live-probe-token"}
                ).status_code
                == 200
            )

            # Publish a real session.completed.v1 message through RabbitMQ.
            await publisher.connect()
            corr_id = uuid4()
            event_id = uuid4()
            body = json.dumps(
                {
                    "event_type": "session.completed",
                    "aggregate_id": str(sid),
                    "deduplication_key": f"session.completed:{sid}",
                    "payload": {"version": 1, "session_id": str(sid)},
                }
            ).encode("utf-8")
            await publisher.publish_confirmed(
                exchange_name=settings.rabbitmq_events_exchange,
                routing_key=settings.rabbitmq_completion_routing_key,
                message_id=str(event_id),
                correlation_id=str(corr_id),
                body=body,
                mandatory=False,
            )

            # Poll until all 3 jobs complete through the live broker + outbox + consumers.
            completed = 0
            for _ in range(60):
                async with pool.acquire() as conn:
                    completed = int(
                        await conn.fetchval(
                            """
                            SELECT COUNT(*)
                            FROM post_call_jobs
                            WHERE session_id = $1 AND status = 'completed'
                            """,
                            sid,
                        )
                    )
                if completed == 3:
                    break
                await asyncio.sleep(0.15)
            assert completed == 3, f"Expected 3 completed jobs, got {completed}"

            async with pool.acquire() as conn:
                archive = await conn.fetchrow(
                    "SELECT * FROM transcripts WHERE session_id = $1", sid
                )
                assert archive is not None and int(archive["turn_count"]) == 2
                art = await conn.fetchrow(
                    "SELECT summary FROM session_artifacts WHERE session_id = $1", sid
                )
                assert art is not None and "₹100" in art["summary"]
                wm = await conn.fetchrow(
                    "SELECT revision FROM workspace_memory WHERE workspace_id = $1", wid
                )
                assert wm is not None and int(wm["revision"]) == 1

            metrics_res = client.get(
                "/metrics", headers={"Authorization": "Bearer live-metrics-token"}
            )
            assert metrics_res.status_code == 200
            assert 'samebench_worker_ready{worker="recall"} 1.0' in metrics_res.text
            assert "samebench_worker_jobs_total{" in metrics_res.text
        finally:
            await worker.stop()
            assert not worker.readiness().ready
    finally:
        for u in users_to_clean:
            await _cleanup_user(pool, u)
        await publisher.close()
        await rabbit.close()
        await pool.close()


_REPO_ROOT = Path(__file__).resolve().parents[3]


def _run_compose(*args: str, check: bool = True) -> None:
    subprocess.run(
        ["docker", "compose", *args],
        cwd=_REPO_ROOT,
        check=check,
        capture_output=True,
        text=True,
        timeout=60,
    )


async def test_recall_broker_disconnect_and_recovery() -> None:
    """Acceptance test: stop RabbitMQ mid-run -> /health 200, /ready 503, /metrics 200 -> recover.

    Requires local Docker Compose access for `docker compose stop/start rabbitmq`.
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    base = _settings()
    settings = base.model_copy(
        update={
            "worker_probe_token": SecretStr("recovery-probe-token"),
            "worker_metrics_token": SecretStr("recovery-metrics-token"),
            "outbox_poll_interval_seconds": 0.2,
            "readiness_check_interval_seconds": 0.3,
            "reaper_poll_interval_seconds": 5.0,
            "shutdown_drain_seconds": 5.0,
        }
    )
    await _ensure_bucket(settings)
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    rabbit = RabbitMQClient(settings)
    publisher = RabbitMQClient(settings)
    storage = S3StorageClient(settings)
    metrics = RecallMetrics()
    users_to_clean: list[UUID] = []

    worker: RecallWorker | None = None
    stopped_broker = False
    try:
        uid, _, src_id, sid = await _seed_ended_session(
            pool,
            turns=[
                (1, "user", "Deleting the cache key avoids stale reads after write.", True, []),
                (2, "agent", "Right, and a concurrent reader race is next.", True, []),
            ],
        )
        users_to_clean.append(uid)

        llm_service = LLMService(client=FixtureLLM(source_id=src_id), settings=settings)
        worker = RecallWorker(
            settings=settings,
            pool=pool,
            rabbit=rabbit,
            storage=storage,
            llm_service=llm_service,
            metrics=metrics,
        )

        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        app.add_middleware(NoStoreMiddleware)
        app.include_router(api_router)
        app.state.runtime = AppRuntime(
            settings=settings,
            metrics=metrics,
            get_readiness=worker.readiness,
            is_loop_healthy=worker.is_supervisor_healthy,
        )
        client = TestClient(app)

        await worker.start()
        for _ in range(40):
            if worker.readiness().ready:
                break
            await asyncio.sleep(0.1)
        assert worker.readiness().ready

        # Disconnect broker mid-run.
        await asyncio.to_thread(_run_compose, "stop", "rabbitmq")
        stopped_broker = True

        # Readiness must flip to 503 BROKER_DOWN while /health and /metrics stay 200.
        for _ in range(40):
            if not worker.readiness().ready:
                break
            await asyncio.sleep(0.25)

        health_res = client.get("/health", headers={"Authorization": "Bearer recovery-probe-token"})
        ready_res = client.get("/ready", headers={"Authorization": "Bearer recovery-probe-token"})
        metrics_res = client.get(
            "/metrics", headers={"Authorization": "Bearer recovery-metrics-token"}
        )
        assert health_res.status_code == 200
        assert ready_res.status_code == 503
        assert ready_res.json()["reason"] == "BROKER_DOWN"
        assert metrics_res.status_code == 200
        assert 'samebench_worker_ready{worker="recall"} 0.0' in metrics_res.text

        # Restore broker and verify automatic readiness + intake recovery.
        await asyncio.to_thread(_run_compose, "up", "-d", "--wait", "rabbitmq")
        stopped_broker = False

        for _ in range(80):
            if worker.readiness().ready:
                break
            await asyncio.sleep(0.25)
        assert worker.readiness().ready, f"Worker failed to recover: {worker.readiness()}"

        # Publish a fresh completion event and confirm all 3 jobs finish after recovery.
        await publisher.connect()
        body = json.dumps(
            {
                "event_type": "session.completed",
                "aggregate_id": str(sid),
                "deduplication_key": f"session.completed:{sid}",
                "payload": {"version": 1, "session_id": str(sid)},
            }
        ).encode("utf-8")
        await publisher.publish_confirmed(
            exchange_name=settings.rabbitmq_events_exchange,
            routing_key=settings.rabbitmq_completion_routing_key,
            message_id=str(uuid4()),
            correlation_id=str(uuid4()),
            body=body,
            mandatory=False,
        )

        completed = 0
        for _ in range(60):
            async with pool.acquire() as conn:
                completed = int(
                    await conn.fetchval(
                        """
                        SELECT COUNT(*)
                        FROM post_call_jobs
                        WHERE session_id = $1 AND status = 'completed'
                        """,
                        sid,
                    )
                )
            if completed == 3:
                break
            await asyncio.sleep(0.15)
        assert completed == 3, f"Expected 3 completed jobs after recovery, got {completed}"
    finally:
        if stopped_broker:
            await asyncio.to_thread(_run_compose, "start", "rabbitmq", check=False)
            await asyncio.to_thread(_run_compose, "up", "-d", "--wait", "rabbitmq", check=False)
        if worker is not None:
            await worker.stop()
        for u in users_to_clean:
            await _cleanup_user(pool, u)
        await publisher.close()
        await rabbit.close()
        await pool.close()
