"""Shared wire contracts, task enums, and durable record types for Recall."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TaskType(StrEnum):
    ARCHIVE_TRANSCRIPT = "archive_transcript"
    CONVERSATION_SYNTHESIS = "conversation_synthesis"
    LEARNING_ANALYSIS = "learning_analysis"


ALL_TASK_TYPES: tuple[TaskType, ...] = (
    TaskType.ARCHIVE_TRANSCRIPT,
    TaskType.CONVERSATION_SYNTHESIS,
    TaskType.LEARNING_ANALYSIS,
)


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    RETRY_WAIT = "retry_wait"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SessionCompletedPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    session_id: UUID


class SessionCompletedEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_type: Literal["session.completed"]
    aggregate_id: UUID
    deduplication_key: str = Field(min_length=1)
    payload: SessionCompletedPayload


class RecallTaskPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    job_id: UUID
    task_type: TaskType
    session_id: UUID
    attempt: int = Field(ge=1)


class RecallTaskEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_type: Literal["recall.task"]
    aggregate_id: UUID
    deduplication_key: str = Field(min_length=1)
    payload: RecallTaskPayload


@dataclass(frozen=True, slots=True)
class SessionContext:
    """Authoritative ended session and ownership context loaded from PostgreSQL."""

    session_id: UUID
    user_id: UUID
    workspace_id: UUID
    status: str
    ended_at: datetime | None
    title: str | None
    title_edited_at: datetime | None
    workspace_title: str
    learning_objective: str | None
    custom_instructions: str | None
    initial_instruction: str | None
    user_status: str
    user_deleted_at: datetime | None
    workspace_deleted_at: datetime | None
    preferred_language: str | None


@dataclass(frozen=True, slots=True)
class TranscriptTurnRecord:
    """One finalized transcript turn ordered by ascending sequence_no."""

    id: UUID
    sequence_no: int
    speaker: Literal["user", "agent"]
    content: str
    start_ms: int
    end_ms: int | None
    interrupted: bool
    citations: list[dict[str, object]]


@dataclass(frozen=True, slots=True)
class JobClaim:
    """Active lease token fencing every durable write for one task execution."""

    job_id: UUID
    session_id: UUID
    user_id: UUID
    workspace_id: UUID
    task_type: TaskType
    attempt: int
    max_attempts: int
    lease_owner: str
    lease_generation: int
    lease_until: datetime
    event_id: UUID
    correlation_id: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ReadinessState:
    """Snapshot served by GET /ready without hitting external dependencies per request."""

    ready: bool
    reason: str | None = None
    storage_degraded: bool = False
    llm_degraded: bool = False
