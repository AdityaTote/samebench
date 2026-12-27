import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.api.dependency import runtime
from src.api.lifespan import Runtime

router = APIRouter()


def authorized(state: Runtime, token: str, metrics: bool = False) -> Response | None:
    probe = state.settings.worker_probe_token.get_secret_value()
    scrape = state.settings.worker_metrics_token.get_secret_value()
    expected = scrape if metrics else probe
    if hmac.compare_digest(token.encode(), f"Bearer {expected}".encode()):
        return None
    other = probe if metrics else scrape
    forbidden = hmac.compare_digest(token.encode(), f"Bearer {other}".encode())
    return JSONResponse(
        {"error": "FORBIDDEN" if forbidden else "UNAUTHORIZED"},
        status_code=403 if forbidden else 401,
        headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
    )


@router.get("/health")
async def health(
    state: Annotated[Runtime, Depends(runtime)], authorization: Annotated[str, Header()] = ""
):
    return authorized(state, authorization) or JSONResponse(
        {"status": "ok"}, headers={"Cache-Control": "no-store"}
    )


@router.get("/ready")
async def ready(
    state: Annotated[Runtime, Depends(runtime)], authorization: Annotated[str, Header()] = ""
):
    denied = authorized(state, authorization)
    if denied is not None:
        return denied
    available = (
        state.ready
        and not state.registry.draining
        and len(state.registry.calls) < state.settings.max_calls
    )
    return JSONResponse(
        {"status": "ready" if available else "unavailable"},
        status_code=200 if available else 503,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/metrics")
async def metrics(
    state: Annotated[Runtime, Depends(runtime)], authorization: Annotated[str, Header()] = ""
):
    denied = authorized(state, authorization, True)
    if denied is not None:
        return denied
    active = f"samebench_tutor_active_calls {len(state.registry.calls)}\n".encode()
    return Response(
        generate_latest() + active,
        media_type=CONTENT_TYPE_LATEST,
        headers={"Cache-Control": "no-store"},
    )
