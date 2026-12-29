import asyncio
import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.worker.delivery.handler import DeliveryHandler, WorkerRepository


@pytest.mark.asyncio
async def test_missing_session_releases_only_connection_before_recording(monkeypatch):
    slot = asyncio.Lock()
    conn = AsyncMock()

    @asynccontextmanager
    async def acquire(**kwargs):
        assert kwargs["timeout"] > 0
        async with slot:
            yield conn

    pool = MagicMock()
    pool.acquire = acquire
    settings = MagicMock(database_command_timeout_seconds=1, rabbitmq_completion_queue="completion")
    handler = DeliveryHandler(settings=settings, pool=pool, service=MagicMock())
    monkeypatch.setattr(WorkerRepository, "load_session_context", AsyncMock(return_value=None))

    async def deliver():
        sid = str(uuid4())
        body = json.dumps(
            {
                "event_type": "session.completed",
                "aggregate_id": sid,
                "deduplication_key": f"session.completed:{sid}",
                "payload": {"version": 1, "session_id": sid},
            }
        ).encode()
        return await handler.handle_completion_delivery(
            body=body, message_id=str(uuid4()), correlation_id=None
        )

    assert await asyncio.wait_for(asyncio.gather(deliver(), deliver()), 2) == [
        "invalid_envelope",
        "invalid_envelope",
    ]
    assert conn.execute.await_count == 2
    conn.execute.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        await deliver()
