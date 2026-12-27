import asyncio
import logging
from collections.abc import AsyncGenerator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack, asynccontextmanager
from typing import TYPE_CHECKING
from uuid import uuid4

import boto3
import httpx
from botocore.config import Config
from fastapi import FastAPI
from pydantic import ValidationError

from src.config import Settings
from src.core.storage import Storage
from src.database.pool import database_pool
from src.worker.indexing.chunk import SentenceDistances
from src.worker.indexing.embed import Gemini
from src.worker.main import Worker
from src.worker.repository import Repository
from src.worker.service import Ingestion

try:
    from src.worker.indexing import semantic as semantic_backend
except (ImportError, OSError):
    semantic_backend = None

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


def create_s3(settings: Settings) -> "S3Client":
    return boto3.client(  # pyright: ignore[reportUnknownMemberType]
        "s3",
        region_name=settings.s3_region,
        endpoint_url=settings.s3_endpoint,
        config=Config(
            connect_timeout=3,
            read_timeout=6,
            retries={"total_max_attempts": 1},
            s3={"addressing_style": "path" if settings.s3_endpoint else "auto"},
        ),
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    try:
        settings = Settings()  # pyright: ignore[reportCallIssue]
    except ValidationError as exc:
        fields = ", ".join(str(item["loc"][0]) for item in exc.errors(include_input=False))
        raise RuntimeError(f"Invalid Index settings: {fields}") from None
    async with AsyncExitStack() as stack:
        pool = await stack.enter_async_context(database_pool(settings))
        client = await stack.enter_async_context(httpx.AsyncClient(timeout=20, trust_env=False))
        # Credential resolution may involve the instance metadata endpoint.
        s3 = await asyncio.to_thread(create_s3, settings)
        executor = ThreadPoolExecutor(
            max_workers=settings.concurrency + 1, thread_name_prefix="index-s3"
        )
        stack.callback(s3.close)
        stack.callback(executor.shutdown, wait=True, cancel_futures=True)
        storage = Storage(s3, settings.s3_bucket, executor)
        gemini = Gemini(
            client,
            settings.gemini_api_key.get_secret_value(),
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            timeout_seconds=settings.embedding_timeout_seconds,
            profile=settings.embedding_profile,
        )
        repository = Repository(pool, f"index-{uuid4()}", settings.lease_seconds)
        semantic: SentenceDistances | None = None
        semantic_version = ""
        if settings.semantic_model:
            try:
                if semantic_backend is None:
                    raise ImportError("Index semantic dependencies are unavailable")
                model = await asyncio.to_thread(
                    semantic_backend.SemanticWindows, settings.semantic_model
                )
                semantic = model.differences
                semantic_version = semantic_backend.MODEL_VERSION
            except Exception as exc:
                logging.getLogger("index.worker").warning(
                    "Semantic splitting unavailable; using recursive splitting (%s)",
                    type(exc).__name__,
                )
        worker = Worker(
            settings,
            Ingestion(
                settings,
                storage,
                repository,
                gemini.embed,
                semantic=semantic,
                semantic_version=semantic_version,
            ),
            storage,
            gemini,
        )
        app.state.worker = worker
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("aio_pika").setLevel(logging.CRITICAL)
        logging.getLogger("aiormq").setLevel(logging.CRITICAL)
        loop = asyncio.create_task(worker.loop())
        try:
            yield
        finally:
            worker.stopping.set()
            await loop
