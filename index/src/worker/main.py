import asyncio
import logging
from contextlib import AsyncExitStack
from time import monotonic

from prometheus_client import CollectorRegistry, Gauge

from src.config import Settings
from src.core.rabbitmq import consume_deliveries, open_ingestion_queue
from src.core.storage import Storage
from src.database.pool import check_schema
from src.worker.extraction.router import check_parser
from src.worker.handler import DeliveryHandler
from src.worker.indexing.embed import Gemini
from src.worker.service import Ingestion

logger = logging.getLogger("index.worker")


class Worker:
    def __init__(
        self, config: Settings, ingestion: Ingestion, storage: Storage, gemini: Gemini
    ) -> None:
        self.config = config
        self.ingestion = ingestion
        self.storage = storage
        self.gemini = gemini
        self.stopping = asyncio.Event()
        self.heartbeat = monotonic()
        self.ready_at = 0.0
        self.reason = "STARTING"
        self.registry = CollectorRegistry()
        self.readiness = Gauge(
            "samebench_worker_ready", "Current worker readiness", ["worker"], registry=self.registry
        ).labels("index")
        self.handler = DeliveryHandler(
            ingestion, config.concurrency, self.registry, self.ready, self.stopping
        )

    def ready(self) -> bool:
        return (
            self.reason == ""
            and monotonic() - self.ready_at < 20
            and not self.stopping.is_set()
            and not self.handler.unhealthy.is_set()
        )

    async def prerequisite(self) -> str:
        if self.gemini.config_invalid or not self.gemini.key.strip():
            return "EMBEDDING_CONFIGURATION"
        try:
            async with asyncio.timeout(6):
                await check_schema(self.ingestion.repository.pool)
        except Exception:
            return "DATABASE_UNAVAILABLE"
        try:
            async with asyncio.timeout(5):
                await self.storage.check()
        except Exception:
            return "STORAGE_UNAVAILABLE"
        return ""

    async def loop(self) -> None:
        parser_available = not self.config.document_parsers or await check_parser(
            tessdata=self.config.tessdata
        )
        self.heartbeat = monotonic()
        if parser_available and self.config.pdf_models:
            parser_available = await check_parser(
                pdf_models=self.config.pdf_models, tessdata=self.config.tessdata
            )
        if parser_available and self.config.legacy_office:
            self.heartbeat = monotonic()
            parser_available = await check_parser(tessdata=self.config.tessdata, legacy=True)
        if parser_available and self.config.speech_model:
            self.heartbeat = monotonic()
            parser_available = await check_parser(
                tessdata=self.config.tessdata, speech_model=self.config.speech_model
            )
        if parser_available and self.config.browser_executable:
            self.heartbeat = monotonic()
            parser_available = await check_parser(
                tessdata=None, browser=self.config.browser_executable
            )
        while not self.stopping.is_set():
            self.heartbeat = monotonic()
            self.reason = await self.prerequisite() if parser_available else "EXTRACTOR_UNAVAILABLE"
            if not self.reason and not self.stopping.is_set():
                await self.subscribe()
            try:
                await asyncio.wait_for(self.stopping.wait(), timeout=2)
            except TimeoutError:
                pass

    async def subscribe(self) -> None:
        self.reason = "BROKER_DOWN"
        self.handler.unhealthy.clear()
        async with AsyncExitStack() as broker:
            try:
                async with asyncio.timeout(8):
                    connection, queue = await broker.enter_async_context(
                        open_ingestion_queue(
                            self.config.rabbitmq_url.get_secret_value(), self.config.prefetch
                        )
                    )
                    # The stack cancels intake, drains deliveries, then closes the connection.
                    broker.push_async_callback(self.handler.drain, self.config.drain_seconds)
                    self.ready_at = monotonic()
                    # The callback can run before basic.consume-ok returns.
                    self.reason = ""
                    await broker.enter_async_context(consume_deliveries(queue, self.handler.handle))
                while not (
                    connection.is_closed or queue.channel.is_closed or self.stopping.is_set()
                ):
                    self.heartbeat = monotonic()
                    if self.handler.unhealthy.is_set():
                        self.reason = "DELIVERY_RECOVERY"
                        break
                    self.reason = await self.prerequisite()
                    if self.reason:
                        break
                    await self.ingestion.repository.recover_expired()
                    self.ready_at = monotonic()
                    try:
                        await asyncio.wait_for(self.stopping.wait(), timeout=2)
                    except TimeoutError:
                        pass
                if not self.reason:
                    self.reason = "DRAINING" if self.stopping.is_set() else "BROKER_DOWN"
            except Exception as exc:
                self.reason = "WORKER_UNAVAILABLE"
                logger.warning("Ingestion intake paused (%s)", type(exc).__name__)
