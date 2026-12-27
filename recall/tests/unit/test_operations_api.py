"""Authenticated internal operations endpoint tests."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from src.api.dependency import AppRuntime
from src.api.middleware import NoStoreMiddleware
from src.api.modules.router import api_router
from src.config import Settings
from src.observability.metrics import RecallMetrics
from src.worker.schema import ReadinessState


def _build_test_app(
    *,
    probe_token: str = "probe-secret-token",
    metrics_token: str = "metrics-secret-token",
    readiness: ReadinessState | None = None,
    supervisor_ok: bool = True,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(NoStoreMiddleware)
    app.include_router(api_router)
    metrics = RecallMetrics()
    state = readiness or ReadinessState(ready=True)
    metrics.set_ready(state.ready)
    app.state.runtime = AppRuntime(
        settings=Settings(  # pyright: ignore[reportCallIssue]
            worker_probe_token=SecretStr(probe_token),
            worker_metrics_token=SecretStr(metrics_token),
        ),
        metrics=metrics,
        get_readiness=lambda: state,
        is_loop_healthy=lambda: supervisor_ok,
    )
    return app


def test_ops_auth_matrix_and_headers() -> None:
    client = TestClient(_build_test_app())

    for route in ("/health", "/ready", "/metrics"):
        res = client.get(route)
        assert res.status_code == 401
        assert res.headers.get("WWW-Authenticate") == "Bearer"
        assert res.headers.get("Cache-Control") == "no-store"

        bad = client.get(route, headers={"Authorization": "Bearer wrong"})
        assert bad.status_code == 401
        assert bad.headers.get("WWW-Authenticate") == "Bearer"

    # Valid wrong scope -> 403
    assert (
        client.get("/health", headers={"Authorization": "Bearer metrics-secret-token"}).status_code
        == 403
    )
    assert (
        client.get("/ready", headers={"Authorization": "Bearer metrics-secret-token"}).status_code
        == 403
    )
    assert (
        client.get("/metrics", headers={"Authorization": "Bearer probe-secret-token"}).status_code
        == 403
    )

    # Correct scopes -> 200
    health = client.get("/health", headers={"Authorization": "Bearer probe-secret-token"})
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert health.headers.get("Cache-Control") == "no-store"

    ready = client.get("/ready", headers={"Authorization": "Bearer probe-secret-token"})
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}

    metrics = client.get("/metrics", headers={"Authorization": "Bearer metrics-secret-token"})
    assert metrics.status_code == 200
    assert "text/plain" in metrics.headers["content-type"]
    assert 'samebench_worker_ready{worker="recall"} 1.0' in metrics.text

    # Public docs/schema disabled
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_ops_fail_closed_when_tokens_absent() -> None:
    client = TestClient(_build_test_app(probe_token="", metrics_token=""))
    for route in ("/health", "/ready", "/metrics"):
        res = client.get(route, headers={"Authorization": "Bearer anything"})
        assert res.status_code == 401


def test_ops_degraded_states() -> None:
    app = _build_test_app(
        readiness=ReadinessState(ready=False, reason="BROKER_DOWN"),
        supervisor_ok=True,
    )
    client = TestClient(app)
    assert (
        client.get("/health", headers={"Authorization": "Bearer probe-secret-token"}).status_code
        == 200
    )
    ready = client.get("/ready", headers={"Authorization": "Bearer probe-secret-token"})
    assert ready.status_code == 503
    assert ready.json() == {"status": "unavailable", "reason": "BROKER_DOWN"}
    # Metrics remain readable while unready.
    metrics = client.get("/metrics", headers={"Authorization": "Bearer metrics-secret-token"})
    assert metrics.status_code == 200
    assert 'samebench_worker_ready{worker="recall"} 0.0' in metrics.text

    stalled = TestClient(_build_test_app(supervisor_ok=False))
    res = stalled.get("/health", headers={"Authorization": "Bearer probe-secret-token"})
    assert res.status_code == 503
