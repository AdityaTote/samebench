"""Expired lease recovery loop for Recall post_call_jobs."""

from __future__ import annotations

import asyncio

import asyncpg
import structlog

from src.config import Settings
from src.observability.metrics import RecallMetrics
from src.worker.execution.repository import WorkerRepository

logger = structlog.get_logger(__name__)


class LeaseReaper:
    """Reclaims expired running post_call_jobs and schedules retry or terminal failure."""

    def __init__(
        self,
        *,
        settings: Settings,
        pool: asyncpg.Pool,
        metrics: RecallMetrics,
    ) -> None:
        self._settings = settings
        self._pool = pool
        self._metrics = metrics

    async def run_once(self) -> tuple[int, int]:
        retried, failed = await WorkerRepository.recover_expired_leases(
            self._pool,
            batch_size=self._settings.reaper_batch_size,
            work_exchange=self._settings.rabbitmq_work_exchange,
            work_routing_key=self._settings.rabbitmq_work_routing_key,
            retry_base_seconds=self._settings.job_retry_base_seconds,
            retry_max_seconds=self._settings.job_retry_max_seconds,
        )
        if retried or failed:
            for _ in range(retried):
                self._metrics.inc_lease_loss("all")
                self._metrics.inc_outcome("all", "retry")
            for _ in range(failed):
                self._metrics.inc_lease_loss("all")
                self._metrics.inc_outcome("all", "failed")
            logger.info("expired_leases_recovered", retried=retried, failed=failed)
        return retried, failed

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("lease_reaper_error", error=type(exc).__name__)
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=self._settings.reaper_poll_interval_seconds,
                )
            except TimeoutError:
                continue
