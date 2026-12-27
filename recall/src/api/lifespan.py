"""FastAPI lifespan managing shared pools, clients, worker startup, and graceful drain."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import structlog
from fastapi import FastAPI

from src.api.dependency import AppRuntime
from src.config import get_settings
from src.core.http import create_http_client
from src.core.llm import LLMClient
from src.core.rabbitmq import RabbitMQClient
from src.core.storage import S3StorageClient
from src.database.pool import create_pool
from src.observability.logging import configure_logging
from src.observability.metrics import RecallMetrics
from src.service.llm import LLMService
from src.worker.main import RecallWorker

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.app_env, settings.log_level)
    metrics = RecallMetrics()

    async with AsyncExitStack() as stack:
        pool = await create_pool(settings)
        stack.push_async_callback(pool.close)

        http_client = create_http_client(settings.llm_timeout_seconds)
        stack.push_async_callback(http_client.aclose)

        rabbit = RabbitMQClient(settings)
        stack.push_async_callback(rabbit.close)

        storage = S3StorageClient(settings)
        llm_client = LLMClient(http_client, settings)
        llm_service = LLMService(client=llm_client, settings=settings)

        worker = RecallWorker(
            settings=settings,
            pool=pool,
            rabbit=rabbit,
            storage=storage,
            llm_service=llm_service,
            metrics=metrics,
        )
        app.state.runtime = AppRuntime(
            settings=settings,
            metrics=metrics,
            get_readiness=worker.readiness,
            is_loop_healthy=worker.is_supervisor_healthy,
        )
        await worker.start()
        stack.push_async_callback(worker.stop)

        logger.info("recall_started", worker_id=settings.worker_id, port=settings.ops_port)
        try:
            yield
        finally:
            logger.info("recall_stopping", worker_id=settings.worker_id)
