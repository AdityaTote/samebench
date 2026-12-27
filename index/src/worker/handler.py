import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from aio_pika.abc import AbstractIncomingMessage
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from pydantic import ValidationError

from src.worker.error import InvalidDelivery
from src.worker.schema import IngestionEvent
from src.worker.service import Ingestion, disposition

logger = logging.getLogger("index.worker")


class DeliveryHandler:
    def __init__(
        self,
        ingestion: Ingestion,
        concurrency: int,
        registry: CollectorRegistry,
        ready: Callable[[], bool],
        stopping: asyncio.Event,
    ) -> None:
        self.ingestion = ingestion
        self.ready = ready
        self.stopping = stopping
        self.unhealthy = asyncio.Event()
        self.tasks: set[asyncio.Task[None]] = set()
        self.slots = asyncio.Semaphore(concurrency)
        self.outcomes = Counter(
            "samebench_worker_jobs_total",
            "Ingestion delivery outcomes",
            ["worker", "task", "outcome"],
            registry=registry,
        )
        self.inflight = Gauge(
            "samebench_worker_inflight",
            "Ingestion jobs in progress",
            ["worker", "task"],
            registry=registry,
        ).labels("index", "index")
        self.duration = Histogram(
            "samebench_worker_job_seconds",
            "Ingestion execution time",
            ["worker", "task"],
            registry=registry,
        ).labels("index", "index")
        self.delivery_age = Histogram(
            "samebench_worker_delivery_age_seconds",
            "Time since ingestion dispatch was recorded",
            ["worker", "task"],
            registry=registry,
        ).labels("index", "index")

    async def handle(self, message: AbstractIncomingMessage) -> None:
        task = asyncio.current_task()
        assert task is not None
        self.tasks.add(task)
        try:
            async with self.slots:
                if not self.ready():
                    if not self.stopping.is_set():
                        self.unhealthy.set()
                    return  # Closing the channel returns deliveries awaiting a slot.
                outcome = await self.process(message)
                await message.ack()
                self.outcomes.labels("index", "index", outcome).inc()
        except Exception as exc:
            # Broker/network exceptions can contain endpoints or source data.
            logger.warning("Delivery left for recovery (%s)", type(exc).__name__)
            self.unhealthy.set()
        finally:
            self.tasks.discard(task)

    async def process(self, message: AbstractIncomingMessage) -> str:
        event: IngestionEvent | None = None
        correlation: UUID | None = None
        repository = self.ingestion.repository
        try:
            correlation = UUID(message.correlation_id or "")
            if len(message.body) > 16384 or message.content_type != "application/json":
                raise InvalidDelivery
            event = IngestionEvent.model_validate_json(message.body)
            if UUID(message.message_id or "") != event.event_id or not correlation.int:
                raise InvalidDelivery
        except (ValidationError, ValueError, InvalidDelivery):
            await repository.failure(event, correlation, message.body, "INVALID_ENVELOPE")
            return "invalid"

        try:
            claim = await repository.claim(event, correlation)
        except InvalidDelivery:
            await repository.failure(event, correlation, message.body, "UNASSIGNABLE_DELIVERY")
            return "invalid"
        if claim is None:
            return "duplicate"
        self.delivery_age.observe(max(0, (datetime.now(UTC) - event.occurred_at).total_seconds()))
        with self.inflight.track_inprogress(), self.duration.time():
            return await disposition(self.ingestion, claim)

    async def drain(self, timeout: float) -> None:
        if self.tasks:
            _, pending = await asyncio.wait(list(self.tasks), timeout=timeout)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
