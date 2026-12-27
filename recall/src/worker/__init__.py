"""Recall post-call worker runtime."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.worker.schema import (
    JobClaim,
    JobStatus,
    ReadinessState,
    SessionContext,
    TaskType,
    TranscriptTurnRecord,
)

if TYPE_CHECKING:
    from src.worker.main import RecallWorker

__all__ = [
    "JobClaim",
    "JobStatus",
    "ReadinessState",
    "RecallWorker",
    "SessionContext",
    "TaskType",
    "TranscriptTurnRecord",
]


def __getattr__(name: str) -> object:
    if name == "RecallWorker":
        from src.worker.main import RecallWorker

        return RecallWorker
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
