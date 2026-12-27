from hmac import compare_digest
from time import monotonic
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.worker.main import Worker

router = APIRouter()
HEADERS = {"Cache-Control": "no-store"}
Authorization = Annotated[str | None, Header()]


def authorize(
    worker: Worker, authorization: str | None, scope: Literal["probe", "metrics"]
) -> JSONResponse | None:
    raw = authorization or ""
    scheme, _, value = raw.partition(" ")
    presented = value.encode("utf-8") if scheme.lower() == "bearer" else b""
    probe_tokens = [secret.get_secret_value().encode() for secret in worker.config.probe_tokens]
    metrics_tokens = [secret.get_secret_value().encode() for secret in worker.config.metrics_tokens]
    probe = any([compare_digest(presented, token) for token in probe_tokens if token])
    metrics = any([compare_digest(presented, token) for token in metrics_tokens if token])
    if not (probe or metrics):
        return JSONResponse(
            {"detail": "Unauthorized"},
            status_code=401,
            headers={**HEADERS, "WWW-Authenticate": "Bearer"},
        )
    if probe == metrics or (scope == "probe" and not probe) or (scope == "metrics" and not metrics):
        return JSONResponse({"detail": "Forbidden"}, status_code=403, headers=HEADERS)
    return None


@router.get("/health")
async def health(request: Request, authorization: Authorization = None) -> Response:
    worker = cast(Worker, request.app.state.worker)
    if denied := authorize(worker, authorization, "probe"):
        return denied
    healthy = monotonic() - worker.heartbeat < 30
    return JSONResponse(
        {"status": "ok" if healthy else "unavailable"},
        status_code=200 if healthy else 503,
        headers=HEADERS,
    )


@router.get("/ready")
async def readiness(request: Request, authorization: Authorization = None) -> Response:
    worker = cast(Worker, request.app.state.worker)
    if denied := authorize(worker, authorization, "probe"):
        return denied
    if worker.ready():
        return JSONResponse({"status": "ready"}, headers=HEADERS)
    return JSONResponse(
        {"status": "unavailable", "reason": worker.reason or "STALE_CHECKS"},
        status_code=503,
        headers=HEADERS,
    )


@router.get("/metrics")
async def metrics(request: Request, authorization: Authorization = None) -> Response:
    worker = cast(Worker, request.app.state.worker)
    if denied := authorize(worker, authorization, "metrics"):
        return denied
    worker.readiness.set(float(worker.ready()))
    return Response(
        generate_latest(worker.registry), headers={**HEADERS, "Content-Type": CONTENT_TYPE_LATEST}
    )
