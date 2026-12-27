"""Top-level RecallWorker owning consumers, outbox relay, lease reaper, and readiness."""

from __future__ import annotations

import asyncio
import time
from contextlib import suppress

import asyncpg
import structlog

from src.config import Settings
from src.core.rabbitmq import RabbitMQClient
from src.core.storage import StorageClientProtocol
from src.database.pool import ping_pool
from src.observability.metrics import RecallMetrics
from src.service.llm import LLMService
from src.worker.delivery.consumer import QueueConsumer
from src.worker.delivery.handler import DeliveryHandler
from src.worker.delivery.outbox import RecallOutboxRelay
from src.worker.delivery.reaper import LeaseReaper
from src.worker.execution.service import RecallWorkerService, TaskHandler
from src.worker.schema import ReadinessState, TaskType
from src.worker.tasks.archive_transcript.service import ArchiveTranscriptService
from src.worker.tasks.learning_analysis.service import LearningAnalysisService
from src.worker.tasks.study_report.service import StudyReportService

logger = structlog.get_logger(__name__)


class RecallWorker:
    """Lifecycle coordinator started inside FastAPI lifespan."""

    def __init__(
        self,
        *,
        settings: Settings,
        pool: asyncpg.Pool,
        rabbit: RabbitMQClient,
        storage: StorageClientProtocol,
        llm_service: LLMService,
        metrics: RecallMetrics,
    ) -> None:
        self._settings = settings
        self._pool = pool
        self._rabbit = rabbit
        self._metrics = metrics

        self._storage_semaphore = asyncio.Semaphore(settings.storage_concurrency)
        self._llm_semaphore = asyncio.Semaphore(settings.llm_concurrency)

        archive_task = ArchiveTranscriptService(
            settings=settings,
            pool=pool,
            storage=storage,
            metrics=metrics,
        )
        study_report_task = StudyReportService(
            settings=settings,
            pool=pool,
            llm_service=llm_service,
            metrics=metrics,
        )
        learning_analysis_task = LearningAnalysisService(
            settings=settings,
            pool=pool,
            llm_service=llm_service,
            metrics=metrics,
        )
        handlers: dict[TaskType, TaskHandler] = {
            TaskType.ARCHIVE_TRANSCRIPT: archive_task.run,
            TaskType.CONVERSATION_SYNTHESIS: study_report_task.run,
            TaskType.LEARNING_ANALYSIS: learning_analysis_task.run,
        }

        self._service = RecallWorkerService(
            settings=settings,
            pool=pool,
            metrics=metrics,
            handlers=handlers,
            storage_semaphore=self._storage_semaphore,
            llm_semaphore=self._llm_semaphore,
        )
        self._delivery_handler = DeliveryHandler(
            settings=settings,
            pool=pool,
            service=self._service,
        )
        self._outbox = RecallOutboxRelay(settings=settings, pool=pool, rabbit=rabbit)
        self._reaper = LeaseReaper(settings=settings, pool=pool, metrics=metrics)

        self._stop_event = asyncio.Event()
        self._readiness = ReadinessState(ready=False, reason="STARTING")
        self._last_heartbeat = time.monotonic()
        self._consumers: list[QueueConsumer] = []
        self._bg_tasks: list[asyncio.Task[None]] = []
        self._draining = False

    def readiness(self) -> ReadinessState:
        return self._readiness

    def is_supervisor_healthy(self) -> bool:
        max_stale = max(15.0, self._settings.readiness_check_interval_seconds * 4.0)
        return (time.monotonic() - self._last_heartbeat) <= max_stale

    def _set_readiness(self, ready: bool, reason: str | None = None) -> None:
        self._readiness = ReadinessState(
            ready=ready,
            reason=reason,
            storage_degraded=not self._settings.storage_configured,
            llm_degraded=not self._settings.llm_configured,
        )
        self._metrics.set_ready(ready)

    async def start(self) -> None:
        self._last_heartbeat = time.monotonic()
        self._bg_tasks.append(asyncio.create_task(self._supervisor_loop()))
        self._bg_tasks.append(asyncio.create_task(self._outbox.run(self._stop_event)))
        self._bg_tasks.append(asyncio.create_task(self._reaper.run(self._stop_event)))

    async def _start_consumers(self) -> None:
        if self._consumers:
            return
        comp_ch, comp_q = await self._rabbit.open_consumer_queue(
            queue_name=self._settings.rabbitmq_completion_queue,
            prefetch_count=self._settings.rabbitmq_prefetch_completion,
        )
        work_ch, work_q = await self._rabbit.open_consumer_queue(
            queue_name=self._settings.rabbitmq_work_queue,
            prefetch_count=self._settings.rabbitmq_prefetch_work,
        )
        completion_consumer = QueueConsumer(
            name="completion",
            channel=comp_ch,
            queue=comp_q,
            handler=lambda body, msg_id, corr_id: self._delivery_handler.handle_completion_delivery(
                body=body, message_id=msg_id, correlation_id=corr_id
            ),
        )
        work_consumer = QueueConsumer(
            name="work",
            channel=work_ch,
            queue=work_q,
            handler=lambda body, msg_id, corr_id: self._delivery_handler.handle_task_delivery(
                body=body, message_id=msg_id, correlation_id=corr_id
            ),
        )
        await completion_consumer.start()
        await work_consumer.start()
        self._consumers = [completion_consumer, work_consumer]

    async def _stop_consumers(self, timeout_seconds: float) -> None:
        consumers = self._consumers
        self._consumers = []
        if consumers:
            await asyncio.gather(
                *(c.stop(drain_timeout_seconds=timeout_seconds) for c in consumers),
                return_exceptions=True,
            )

    async def _supervisor_loop(self) -> None:
        while not self._stop_event.is_set():
            self._last_heartbeat = time.monotonic()
            if self._draining:
                return
            try:
                await ping_pool(self._pool)
            except Exception as exc:
                self._set_readiness(False, "DATABASE_DOWN")
                logger.warning("readiness_db_check_failed", error=type(exc).__name__)
                await self._stop_consumers(timeout_seconds=2.0)
                await self._sleep_interval()
                continue

            if not self._settings.storage_configured and not self._settings.llm_configured:
                self._set_readiness(False, "MISSING_TASK_CONFIG")
                await self._stop_consumers(timeout_seconds=2.0)
                await self._sleep_interval()
                continue

            try:
                if not self._rabbit.is_connected:
                    await self._rabbit.connect()
                await self._start_consumers()
                self._set_readiness(True, None)
            except Exception as exc:
                self._set_readiness(False, "BROKER_DOWN")
                logger.warning("readiness_broker_check_failed", error=type(exc).__name__)
                await self._stop_consumers(timeout_seconds=2.0)

            await self._sleep_interval()

    async def _sleep_interval(self) -> None:
        with suppress(TimeoutError):
            await asyncio.wait_for(
                self._stop_event.wait(),
                timeout=self._settings.readiness_check_interval_seconds,
            )

    async def stop(self) -> None:
        self._draining = True
        self._set_readiness(False, "DRAINING")
        self._stop_event.set()
        await self._stop_consumers(timeout_seconds=self._settings.shutdown_drain_seconds)
        for task in self._bg_tasks:
            task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
        self._bg_tasks.clear()
