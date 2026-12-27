import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass

import asyncpg
import structlog
from fastapi import FastAPI
from loguru import logger as sdk_logger
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from samebench_e5 import E5

from src.agent.main import Registry
from src.agent.retrieval.service import Retrieval
from src.agent.session.repository import SessionRepository
from src.api.modules.signaling.auth import GrantVerifier
from src.config import Settings
from src.database.pool import create_pool


@dataclass
class Runtime:
    settings: Settings
    registry: Registry
    verifier: GrantVerifier
    ready: bool = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()  # pyright: ignore[reportCallIssue]
    verifier = GrantVerifier(settings)
    sdk_logger.disable("pipecat")
    await asyncio.to_thread(
        LocalSmartTurnAnalyzerV3, smart_turn_model_path=str(settings.indic_smart_turn_model_path)
    )
    await asyncio.to_thread(SileroVADAnalyzer)
    embedding = await asyncio.to_thread(E5, settings.embedding_model_path)
    pool = await create_pool(settings)
    try:
        repository = SessionRepository(pool, settings.lease_seconds)
        runtime = Runtime(
            settings,
            Registry(
                repository,
                Retrieval(repository, embedding.query),
                settings,
            ),
            verifier,
        )
        app.state.runtime = runtime

        async def recover():
            while True:
                try:
                    await repository.recover()
                    runtime.ready = True
                except (asyncpg.PostgresError, OSError, TimeoutError):
                    runtime.ready = False
                    structlog.get_logger().warning("session_recovery_unavailable")
                await asyncio.sleep(settings.recovery_interval_seconds)

        task = asyncio.create_task(recover())
        try:
            yield
        finally:
            runtime.ready = False
            await runtime.registry.drain()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
    finally:
        await pool.close()
