"""Typed runtime state and constant-time Bearer scope authentication."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException, Request, status

from src.config import Settings
from src.observability.metrics import RecallMetrics
from src.worker.schema import ReadinessState


@dataclass(slots=True)
class AppRuntime:
    """Shared process runtime stored on app.state.runtime."""

    settings: Settings
    metrics: RecallMetrics
    get_readiness: object  # Callable[[], ReadinessState]
    is_loop_healthy: object  # Callable[[], bool]

    def readiness(self) -> ReadinessState:
        fn = self.get_readiness
        return fn()  # type: ignore[operator]

    def loop_healthy(self) -> bool:
        fn = self.is_loop_healthy
        return fn()  # type: ignore[operator]


def get_runtime(request: Request) -> AppRuntime:
    return request.app.state.runtime


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization scheme",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return parts[1].strip()


def _verify_scope(
    *,
    authorization: str | None,
    required_scope: Literal["worker:probe", "worker:metrics"],
    settings: Settings,
) -> None:
    token = _extract_bearer_token(authorization)
    probe_secret = settings.worker_probe_token.get_secret_value()
    metrics_secret = settings.worker_metrics_token.get_secret_value()

    # Fail closed if credentials are not provisioned.
    if not probe_secret and not metrics_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Worker credentials not configured",
            headers={"WWW-Authenticate": "Bearer"},
        )

    matches_probe = bool(probe_secret) and hmac.compare_digest(token, probe_secret)
    matches_metrics = bool(metrics_secret) and hmac.compare_digest(token, metrics_secret)

    if not matches_probe and not matches_metrics:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if required_scope == "worker:probe" and not matches_probe:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient scope",
        )
    if required_scope == "worker:metrics" and not matches_metrics:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient scope",
        )


def require_probe_scope(
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    authorization: Annotated[str | None, Header()] = None,
) -> AppRuntime:
    _verify_scope(
        authorization=authorization,
        required_scope="worker:probe",
        settings=runtime.settings,
    )
    return runtime


def require_metrics_scope(
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    authorization: Annotated[str | None, Header()] = None,
) -> AppRuntime:
    _verify_scope(
        authorization=authorization,
        required_scope="worker:metrics",
        settings=runtime.settings,
    )
    return runtime
