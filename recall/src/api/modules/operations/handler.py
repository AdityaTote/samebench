"""Authenticated /health, /ready, and /metrics endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import JSONResponse

from src.api.dependency import AppRuntime, require_metrics_scope, require_probe_scope

router = APIRouter()


@router.get("/health")
async def health(
    runtime: Annotated[AppRuntime, Depends(require_probe_scope)],
) -> Response:
    if not runtime.loop_healthy():
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable", "reason": "SUPERVISOR_STALLED"},
        )
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ok"})


@router.get("/ready")
async def ready(
    runtime: Annotated[AppRuntime, Depends(require_probe_scope)],
) -> Response:
    state = runtime.readiness()
    if not state.ready:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable", "reason": state.reason or "NOT_READY"},
        )
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ready"})


@router.get("/metrics")
async def metrics(
    runtime: Annotated[AppRuntime, Depends(require_metrics_scope)],
) -> Response:
    payload, content_type = runtime.metrics.render()
    return Response(content=payload, media_type=content_type, status_code=status.HTTP_200_OK)
