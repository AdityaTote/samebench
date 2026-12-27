"""Task execution orchestration: lease renewal, concurrency limits, and outcome settlement."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime

import asyncpg
import structlog

from src.config import Settings
from src.observability.metrics import RecallMetrics
from src.worker.error import (
    AccessDeniedError,
    InvalidEnvelopeError,
    LeaseLostError,
    PermanentTaskError,
    RecallError,
    TransientTaskError,
)
from src.worker.execution.repository import WorkerRepository
from src.worker.schema import JobClaim, TaskType

logger = structlog.get_logger(__name__)

TaskHandler = Callable[[JobClaim], Awaitable[None]]


class RecallWorkerService:
    """Executes already-claimed Recall jobs with lease renewal and bounded semaphores."""

    def __init__(
        self,
        *,
        settings: Settings,
        pool: asyncpg.Pool,
        metrics: RecallMetrics,
        handlers: dict[TaskType, TaskHandler],
        storage_semaphore: asyncio.Semaphore,
        llm_semaphore: asyncio.Semaphore,
    ) -> None:
        self._settings = settings
        self._pool = pool
        self._metrics = metrics
        self._handlers = handlers
        self._storage_semaphore = storage_semaphore
        self._llm_semaphore = llm_semaphore

    async def execute_claimed_job(self, claim: JobClaim) -> str:
        task_label = claim.task_type.value
        queue_age = max(0.0, (datetime.now(UTC) - claim.created_at).total_seconds())
        self._metrics.queue_age_seconds.labels(worker="recall", task=task_label).observe(queue_age)

        handler = self._handlers.get(claim.task_type)
        if handler is None:
            outcome = await self._settle_error(
                claim,
                error_code="UNKNOWN_TASK_TYPE",
                error_message=f"No handler registered for {task_label}",
                force_terminal=True,
            )
            self._metrics.inc_outcome(task_label, outcome)
            return outcome

        semaphore = (
            self._storage_semaphore
            if claim.task_type == TaskType.ARCHIVE_TRANSCRIPT
            else self._llm_semaphore
        )
        dependency = "storage" if claim.task_type == TaskType.ARCHIVE_TRANSCRIPT else "llm"

        start_mono = asyncio.get_running_loop().time()
        renew_stop = asyncio.Event()
        renew_task = asyncio.create_task(self._renew_loop(claim, renew_stop))
        self._metrics.inflight.labels(worker="recall", task=task_label).inc()

        try:
            async with semaphore:
                await handler(claim)
            self._metrics.set_dependency_degraded(dependency, False)
            self._metrics.inc_outcome(task_label, "completed")
            return "completed"
        except LeaseLostError:
            self._metrics.inc_lease_loss(task_label)
            self._metrics.inc_outcome(task_label, "lease_lost")
            return "lease_lost"
        except AccessDeniedError as exc:
            await WorkerRepository.cancel_job_if_claimed(
                self._pool,
                claim=claim,
                error_code=exc.code,
                error_message=exc.message,
            )
            self._metrics.inc_outcome(task_label, "cancelled")
            return "cancelled"
        except (InvalidEnvelopeError, PermanentTaskError) as exc:
            outcome = await self._settle_error(
                claim,
                error_code=exc.code,
                error_message=exc.message,
                force_terminal=True,
            )
            self._metrics.inc_outcome(task_label, outcome)
            logger.warning(
                "task_failed_permanent",
                task=task_label,
                error_code=exc.code,
                correlation_id=str(claim.correlation_id),
            )
            return outcome
        except TransientTaskError as exc:
            self._metrics.set_dependency_degraded(dependency, True)
            outcome = await self._settle_error(
                claim,
                error_code=exc.code,
                error_message=exc.message,
                force_terminal=False,
            )
            self._metrics.inc_outcome(task_label, outcome)
            logger.warning(
                "task_failed_transient",
                task=task_label,
                outcome=outcome,
                error_code=exc.code,
                attempt=claim.attempt,
                correlation_id=str(claim.correlation_id),
            )
            return outcome
        except RecallError as exc:
            outcome = await self._settle_error(
                claim,
                error_code=exc.code,
                error_message=exc.message,
                force_terminal=False,
            )
            self._metrics.inc_outcome(task_label, outcome)
            return outcome
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            outcome = await self._settle_error(
                claim,
                error_code="UNEXPECTED_ERROR",
                error_message=f"Unexpected task error ({type(exc).__name__})",
                force_terminal=False,
            )
            self._metrics.inc_outcome(task_label, outcome)
            logger.exception(
                "task_unexpected_error",
                task=task_label,
                error_type=type(exc).__name__,
                correlation_id=str(claim.correlation_id),
            )
            return outcome
        finally:
            renew_stop.set()
            renew_task.cancel()
            with suppress(asyncio.CancelledError):
                await renew_task
            elapsed = max(0.0, asyncio.get_running_loop().time() - start_mono)
            self._metrics.job_duration_seconds.labels(worker="recall", task=task_label).observe(
                elapsed
            )
            self._metrics.inflight.labels(worker="recall", task=task_label).dec()

    async def _settle_error(
        self,
        claim: JobClaim,
        *,
        error_code: str,
        error_message: str,
        force_terminal: bool,
    ) -> str:
        return await WorkerRepository.schedule_retry_or_fail(
            self._pool,
            claim=claim,
            error_code=error_code,
            error_message=error_message,
            force_terminal=force_terminal,
            work_exchange=self._settings.rabbitmq_work_exchange,
            work_routing_key=self._settings.rabbitmq_work_routing_key,
            retry_base_seconds=self._settings.job_retry_base_seconds,
            retry_max_seconds=self._settings.job_retry_max_seconds,
        )

    async def _renew_loop(self, claim: JobClaim, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=self._settings.job_lease_renew_seconds,
                )
                return
            except TimeoutError:
                pass
            try:
                renewed = await WorkerRepository.renew_lease(
                    self._pool,
                    claim=claim,
                    lease_seconds=self._settings.job_lease_seconds,
                )
                if renewed is None:
                    return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("lease_renew_failed", error=type(exc).__name__)
