"""Delivery validation, completion scheduling, and claim handoff to RecallWorkerService."""

from __future__ import annotations

import json
from time import monotonic
from uuid import UUID

import asyncpg
import structlog
from pydantic import ValidationError

from src.config import Settings
from src.worker.execution.repository import WorkerRepository
from src.worker.execution.service import RecallWorkerService
from src.worker.schema import RecallTaskEnvelope, SessionCompletedEnvelope
from src.worker.utils import delivery_failure_key, parse_uuid_optional

logger = structlog.get_logger(__name__)


class DeliveryHandler:
    """Translates raw RabbitMQ deliveries into durable dispositions or claimed task runs."""

    def __init__(
        self,
        *,
        settings: Settings,
        pool: asyncpg.Pool,
        service: RecallWorkerService,
    ) -> None:
        self._settings = settings
        self._pool = pool
        self._service = service

    async def handle_completion_delivery(
        self,
        *,
        body: bytes,
        message_id: str | None,
        correlation_id: str | None,
    ) -> str:
        """Validate session.completed.v1 and schedule missing jobs atomically."""
        event_uuid = parse_uuid_optional(message_id)
        corr_uuid = parse_uuid_optional(correlation_id) or event_uuid or UUID(int=0)
        try:
            raw = json.loads(body.decode("utf-8"))
            envelope = SessionCompletedEnvelope.model_validate(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_completion_queue,
                failure_key=delivery_failure_key(message_id=message_id, body=body),
                event_id=event_uuid,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="INVALID_ENVELOPE",
                error_message=f"Malformed session.completed envelope ({type(exc).__name__})",
            )
            return "invalid_envelope"

        if envelope.aggregate_id != envelope.payload.session_id:
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_completion_queue,
                failure_key=delivery_failure_key(message_id=message_id, body=body),
                event_id=event_uuid,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="MISMATCHED_SESSION_ID",
                error_message="Envelope aggregate_id does not match payload.session_id",
            )
            return "invalid_envelope"

        session_id = envelope.payload.session_id
        started = monotonic()
        timeout = self._settings.database_command_timeout_seconds
        async with self._pool.acquire(timeout=timeout) as conn:
            logger.debug(
                "completion_pool_acquired",
                wait_ms=round((monotonic() - started) * 1000, 2),
                busy=self._pool.get_size() - self._pool.get_idle_size(),
                capacity=self._pool.get_max_size(),
            )
            ctx = await WorkerRepository.load_session_context(conn, session_id)
            if ctx is None:
                counts = None
            else:
                if (
                    ctx.status != "ended"
                    or ctx.workspace_deleted_at is not None
                    or ctx.user_deleted_at is not None
                    or ctx.user_status != "active"
                ):
                    logger.info(
                        "completion_skipped_ineligible",
                        status=ctx.status,
                        correlation_id=str(corr_uuid),
                    )
                    return "skipped_ineligible"

                counts = await WorkerRepository.count_turns_by_finality(conn, session_id)

        if counts is None:
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_completion_queue,
                failure_key=f"missing-session:{session_id}",
                event_id=event_uuid,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="SESSION_NOT_FOUND",
                error_message="Completed event referenced an unknown session",
            )
            return "invalid_envelope"

        final_count, non_final_count = counts
        if non_final_count > 0:
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_completion_queue,
                failure_key=f"unresolved-turns:{session_id}",
                event_id=event_uuid,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="UNRESOLVED_TURNS",
                error_message="Ended session still contains non-final transcript turns",
            )
            return "flagged_unresolved"

        if final_count == 0:
            logger.info("completion_skipped_empty", correlation_id=str(corr_uuid))
            return "skipped_ineligible"

        created = await WorkerRepository.schedule_missing_jobs(
            self._pool,
            session_id=session_id,
            correlation_id=corr_uuid if corr_uuid.int != 0 else session_id,
            work_exchange=self._settings.rabbitmq_work_exchange,
            work_routing_key=self._settings.rabbitmq_work_routing_key,
            max_attempts=self._settings.job_max_attempts,
        )
        if not created:
            return "skipped_duplicate"
        logger.info(
            "post_call_jobs_scheduled",
            job_count=len(created),
            correlation_id=str(corr_uuid),
        )
        return "scheduled"

    async def handle_task_delivery(
        self,
        *,
        body: bytes,
        message_id: str | None,
        correlation_id: str | None,
    ) -> str:
        """Validate, claim, and dispatch one recall.task.v1 delivery."""
        event_uuid = parse_uuid_optional(message_id)
        corr_uuid = parse_uuid_optional(correlation_id) or event_uuid or UUID(int=0)

        try:
            raw = json.loads(body.decode("utf-8"))
            envelope = RecallTaskEnvelope.model_validate(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_work_queue,
                failure_key=delivery_failure_key(message_id=message_id, body=body),
                event_id=event_uuid,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="INVALID_ENVELOPE",
                error_message=f"Malformed recall.task envelope ({type(exc).__name__})",
            )
            return "invalid_envelope"

        if event_uuid is None:
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_work_queue,
                failure_key=delivery_failure_key(message_id=message_id, body=body),
                event_id=None,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="MISSING_EVENT_ID",
                error_message="recall.task delivery missing valid UUID message_id",
            )
            return "invalid_envelope"

        if envelope.aggregate_id != envelope.payload.job_id:
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_work_queue,
                failure_key=delivery_failure_key(message_id=message_id, body=body),
                event_id=event_uuid,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="MISMATCHED_JOB_ID",
                error_message="Envelope aggregate_id does not match payload.job_id",
            )
            return "invalid_envelope"

        payload = envelope.payload
        state = await WorkerRepository.lookup_job_state(self._pool, payload.job_id)
        if state is None:
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_work_queue,
                failure_key=f"missing-job:{payload.job_id}",
                event_id=event_uuid,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="JOB_NOT_FOUND",
                error_message="recall.task referenced an unknown job_id",
            )
            return "invalid_envelope"

        if (
            state["session_id"] != payload.session_id
            or state["task_type"] != payload.task_type.value
        ):
            await WorkerRepository.upsert_worker_failure(
                self._pool,
                queue_name=self._settings.rabbitmq_work_queue,
                failure_key=delivery_failure_key(message_id=message_id, body=body),
                event_id=event_uuid,
                correlation_id=parse_uuid_optional(correlation_id),
                error_code="JOB_MISMATCH",
                error_message="Delivery metadata disagrees with durable post_call_jobs row",
            )
            return "invalid_envelope"

        if state["status"] in ("completed", "failed", "cancelled"):
            return "skipped_stale"

        if state["last_event_id"] != event_uuid or int(state["attempt"]) != payload.attempt:
            return "skipped_stale"

        claim = await WorkerRepository.claim_job(
            self._pool,
            job_id=payload.job_id,
            session_id=payload.session_id,
            task_type=payload.task_type,
            attempt=payload.attempt,
            event_id=event_uuid,
            correlation_id=corr_uuid if corr_uuid.int != 0 else event_uuid,
            worker_id=self._settings.worker_id,
            lease_seconds=self._settings.job_lease_seconds,
        )
        if claim is None:
            return "skipped_stale"

        return await self._service.execute_claimed_job(claim)
