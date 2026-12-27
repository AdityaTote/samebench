import asyncio
import base64
import hashlib
import os
from collections.abc import Awaitable, Callable
from typing import cast
from uuid import UUID, uuid4

import aio_pika
import httpx
import pytest

from src.api.lifespan import lifespan
from src.main import app
from src.worker.error import IngestionError, InvalidDelivery
from src.worker.indexing.embed import Gemini
from src.worker.main import Worker
from src.worker.schema import PROFILE, QUEUE, ROUTE, WORK, IngestionEvent

DESK_URL = os.environ.get("INDEX_TEST_DESK_URL")
pytestmark = pytest.mark.skipif(not DESK_URL, reason="Requires isolated Desk and Compose services")
PROBE = {"Authorization": "Bearer index-probe-fixture"}
METRICS = {"Authorization": "Bearer index-metrics-fixture"}


async def eventually[T](get: Callable[[], Awaitable[T]], accept: Callable[[T], bool]) -> T:
    async with asyncio.timeout(30):
        while True:
            value = await get()
            if accept(value):
                return value
            await asyncio.sleep(0.2)


def data(response: httpx.Response, code: int) -> dict[str, object]:
    assert response.status_code == code, response.text
    return cast(dict[str, object], response.json()["data"])


async def signup(desk: httpx.AsyncClient) -> dict[str, str]:
    response = await desk.post(
        "/api/v1/auth/credential/signup",
        json={"email": f"index-{uuid4().hex}@example.test", "password": "Samebench!123abc"},
        headers={"Origin": "http://localhost:3000"},
    )
    return {"Authorization": f"Bearer {data(response, 201)['access_token']}"}


async def test_desk_to_search_and_failed_replacement(monkeypatch: pytest.MonkeyPatch) -> None:
    token_calls: list[str] = []
    checkpoint_reached = asyncio.Event()
    resume = asyncio.Event()
    deletion_ready = asyncio.Event()
    deleted = asyncio.Event()

    async def fixture_embedding(_gemini: Gemini, text: str) -> list[float]:
        token_calls.append(text)
        if "permanent fixture error" in text:
            raise IngestionError("FIXTURE_FAILURE", "Synthetic provider failure.")
        if "held after checkpoint" in text and not resume.is_set():
            checkpoint_reached.set()
            await resume.wait()
        if "held for source removal" in text:
            deletion_ready.set()
            await deleted.wait()
        if (
            "transient fixture error" in text
            and sum("transient fixture error" in call for call in token_calls) == 1
        ):
            raise IngestionError("FIXTURE_TRANSIENT", "Synthetic provider timeout.", retryable=True)
        return [1.0] + [0.0] * 767

    monkeypatch.setattr(Gemini, "embed", fixture_embedding)
    monkeypatch.setenv("INDEX_GEMINI_API_KEY", "no-network-fixture")
    monkeypatch.setenv("INDEX_PROBE_TOKENS", '["index-probe-fixture"]')
    monkeypatch.setenv("INDEX_METRICS_TOKENS", '["index-metrics-fixture"]')
    monkeypatch.setenv("INDEX_DOCUMENT_PARSERS", "false")
    assert DESK_URL is not None
    async with (
        lifespan(app),
        httpx.AsyncClient(base_url=DESK_URL) as desk,
        httpx.AsyncClient(
            base_url="http://index.test", transport=httpx.ASGITransport(app=app)
        ) as ops,
    ):
        for path, credentials in [("/health", PROBE), ("/ready", PROBE), ("/metrics", METRICS)]:
            unauthenticated = await ops.get(path)
            assert unauthenticated.status_code == 401
            assert unauthenticated.headers["www-authenticate"] == "Bearer"
            assert (
                await ops.get(path, headers={"Authorization": "Bearer invalid"})
            ).status_code == 401
            assert (
                await ops.get(path, headers=METRICS if credentials == PROBE else PROBE)
            ).status_code == 403
        await eventually(
            lambda: ops.get("/ready", headers=PROBE), lambda response: response.status_code == 200
        )
        assert (await ops.get("/health", headers=PROBE)).status_code == 200
        assert (await ops.get("/metrics", headers=METRICS)).status_code == 200

        auth = await signup(desk)
        other_auth = await signup(desk)

        async def create_workspace(headers: dict[str, str]) -> UUID:
            response = await desk.post(
                "/api/v1/workspaces",
                json={"title": "Index integration"},
                headers={**headers, "Idempotency-Key": str(uuid4())},
            )
            return UUID(str(data(response, 201)["workspace_id"]))

        workspace = await create_workspace(auth)
        other = await create_workspace(other_auth)
        sources_url = f"/api/v1/workspaces/{workspace}/sources"
        worker = cast(Worker, app.state.worker)
        repository = worker.ingestion.repository
        pool = repository.pool

        async def paste(text: str) -> dict[str, object]:
            return data(
                await desk.post(
                    sources_url,
                    json={"input_kind": "paste", "text": text, "title": "Cache"},
                    headers={**auth, "Idempotency-Key": str(uuid4())},
                ),
                202,
            )

        async def catalog(source: object, target: str) -> dict[str, object]:
            async def get() -> dict[str, object]:
                return data(await desk.get(f"/api/v1/sources/{source}", headers=auth), 200)

            return await eventually(get, lambda item: item["target_status"] == target)

        text = "स्मृति" + "a" * (8192 - len("स्मृति".encode()))
        inline = await paste(text)
        stored = await paste(text + "b")
        for source, is_inline in [(inline, True), (stored, False)]:
            assert (await catalog(source["source_id"], "ready"))["latest_is_searchable"] is True
            row = await pool.fetchrow(
                """SELECT inline_text, object_key, manifest_ref FROM source_versions WHERE source_id=$1""",
                UUID(str(source["source_id"])),
            )
            assert (
                row
                and bool(row["inline_text"]) == is_inline
                and bool(row["object_key"]) != is_inline
            )
            assert row["manifest_ref"]

        uploaded_bytes = b"# Cache\n\nA TTL bounds stale data.\n"
        uploaded = data(
            await desk.post(
                f"{sources_url}/uploads",
                headers={**auth, "Idempotency-Key": str(uuid4())},
                json={
                    "filename": "notes.txt",
                    "mime_type": "text/plain",
                    "size_bytes": len(uploaded_bytes),
                    "checksum_sha256": base64.b64encode(
                        hashlib.sha256(uploaded_bytes).digest()
                    ).decode(),
                },
            ),
            201,
        )
        upload = cast(dict[str, object], uploaded["upload"])
        put = await desk.put(
            str(upload["url"]),
            headers=cast(dict[str, str], upload["headers"]),
            content=uploaded_bytes,
        )
        assert put.is_success
        uploaded_id = uploaded["source_id"]
        await desk.post(f"/api/v1/sources/{uploaded_id}/versions/1/complete", headers=auth)
        await catalog(uploaded_id, "ready")

        job_id = UUID(str(inline["job_id"]))
        envelope = await pool.fetchrow(
            """SELECT payload::text AS body, correlation_id FROM outbox_events
               WHERE aggregate_id=$1 AND event_type=$2""",
            job_id,
            ROUTE,
        )
        assert envelope
        event = IngestionEvent.model_validate_json(envelope["body"])
        with pytest.raises(InvalidDelivery):
            await repository.claim(
                event.model_copy(update={"workspace_id": other}), envelope["correlation_id"]
            )
        assert await repository.claim(event, envelope["correlation_id"]) is None
        async with await aio_pika.connect(worker.config.rabbitmq_url.get_secret_value()) as broker:
            channel = await broker.channel()
            exchange = await channel.get_exchange(WORK)
            call_count = len(token_calls)
            await exchange.publish(
                aio_pika.Message(
                    envelope["body"].encode(),
                    content_type="application/json",
                    message_id=str(event.event_id),
                    correlation_id=str(envelope["correlation_id"]),
                ),
                routing_key=ROUTE,
            )
            await exchange.publish(
                aio_pika.Message(b"not-json", content_type="application/json"), routing_key=ROUTE
            )

            async def failures() -> object:
                return await pool.fetchval(
                    "SELECT attempts FROM worker_failures WHERE queue_name=$1 AND failure_key=$2",
                    QUEUE,
                    hashlib.sha256(b"not-json").hexdigest(),
                )

            await eventually(failures, lambda value: isinstance(value, int) and value >= 1)
            assert len(token_calls) == call_count

        for scope, expected in [(workspace, 1), (other, 0)]:
            count = await pool.fetchval(
                """SELECT count(*) FROM visible_chunks WHERE workspace_id=$1 AND embedding_profile=$2
                   AND search_vector @@ plainto_tsquery('simple','TTL')""",
                scope,
                PROFILE,
            )
            assert count == expected
            dense = await pool.fetchval(
                """SELECT count(*) FROM visible_chunks WHERE workspace_id=$1 AND embedding_profile=$2
                   AND embedding <=> $3::text::vector < 0.01""",
                scope,
                PROFILE,
                "[" + ",".join(["1"] + ["0"] * 767) + "]",
            )
            assert bool(dense) == bool(expected)
        assert (
            await desk.get(f"/api/v1/sources/{uploaded_id}", headers=other_auth)
        ).status_code == 404

        retry = await paste("transient fixture error")
        await catalog(retry["source_id"], "ready")
        assert (
            await pool.fetchval(
                "SELECT attempt FROM ingestion_jobs WHERE id=$1", UUID(str(retry["job_id"]))
            )
            == 2
        )

        replacement = data(
            await desk.post(
                f"/api/v1/sources/{uploaded_id}/versions",
                json={"input_kind": "paste", "text": "permanent fixture error"},
                headers={**auth, "Idempotency-Key": str(uuid4())},
            ),
            202,
        )
        failed = await catalog(uploaded_id, "failed")
        assert failed["active_version"] == 1 and failed["target_version"] == 2
        assert failed["is_searchable"] is True and failed["latest_is_searchable"] is False
        replacement_job = UUID(str(replacement["job_id"]))
        assert await repository.replay(replacement_job)
        await catalog(uploaded_id, "failed")
        assert (
            await pool.fetchval(
                "SELECT replay_count FROM ingestion_jobs WHERE id=$1", replacement_job
            )
            == 1
        )

        retry_after_checkpoint = await paste(
            "\n\n".join(f"checkpoint evidence {n}" for n in range(8)) + "\n\nheld after checkpoint"
        )
        async with asyncio.timeout(15):
            await checkpoint_reached.wait()
        checkpoint_job = UUID(str(retry_after_checkpoint["job_id"]))
        checkpoint_source = UUID(str(retry_after_checkpoint["source_id"]))
        staged = await pool.fetchval(
            """SELECT count(*) FROM chunks c JOIN source_versions v ON c.source_version_id=v.id
               WHERE v.source_id=$1""",
            checkpoint_source,
        )
        assert staged == 8
        assert (
            await pool.fetchval(
                "SELECT count(*) FROM visible_chunks WHERE source_id=$1", checkpoint_source
            )
            == 0
        )
        dispatch = await pool.fetchrow(
            """SELECT o.payload::text AS body, o.correlation_id FROM outbox_events o
               JOIN ingestion_jobs j ON j.last_event_id=o.id WHERE j.id=$1""",
            checkpoint_job,
        )
        assert dispatch
        original_attempt = IngestionEvent.model_validate_json(dispatch["body"])
        assert await repository.claim(original_attempt, dispatch["correlation_id"]) is None

        try:
            await pool.execute(
                "UPDATE ingestion_jobs SET lease_until=now()-interval '1 second' WHERE id=$1",
                checkpoint_job,
            )
            await repository.recover_expired()
        finally:
            resume.set()
        await catalog(checkpoint_source, "ready")
        assert sum("checkpoint evidence" in call for call in token_calls) == 8
        assert (
            await pool.fetchval("SELECT attempt FROM ingestion_jobs WHERE id=$1", checkpoint_job)
            == 2
        )

        assert await repository.claim(original_attempt, dispatch["correlation_id"]) is None

        removed = await paste("held for source removal")
        try:
            async with asyncio.timeout(15):
                await deletion_ready.wait()
            deleted_id = UUID(str(removed["source_id"]))
            response = await desk.delete(f"/api/v1/sources/{deleted_id}", headers=auth)
            assert response.is_success
        finally:
            deleted.set()
        assert (await desk.get(f"/api/v1/sources/{deleted_id}", headers=auth)).status_code == 404
        removed_job = UUID(str(removed["job_id"]))
        assert (
            await pool.fetchval("SELECT status FROM ingestion_jobs WHERE id=$1", removed_job)
            == "cancelled"
        )
        assert (
            await pool.fetchval(
                "SELECT count(*) FROM visible_chunks WHERE source_id=$1", deleted_id
            )
            == 0
        )
