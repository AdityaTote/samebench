"""Unit tests for worker envelope helpers and retry backoff bounds."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.worker.schema import RecallTaskEnvelope, SessionCompletedEnvelope
from src.worker.utils import (
    compute_retry_delay_seconds,
    delivery_failure_key,
    parse_uuid_optional,
    sanitize_error_message,
)


def test_envelope_validation_keeps_contracts_distinct() -> None:
    sid = uuid4()
    jid = uuid4()

    comp = SessionCompletedEnvelope.model_validate(
        {
            "event_type": "session.completed",
            "aggregate_id": str(sid),
            "deduplication_key": f"session.completed:{sid}",
            "payload": {"version": 1, "session_id": str(sid)},
        }
    )
    assert comp.payload.session_id == sid

    task = RecallTaskEnvelope.model_validate(
        {
            "event_type": "recall.task",
            "aggregate_id": str(jid),
            "deduplication_key": f"recall:{jid}:1",
            "payload": {
                "version": 1,
                "job_id": str(jid),
                "task_type": "learning_analysis",
                "session_id": str(sid),
                "attempt": 1,
            },
        }
    )
    assert task.payload.job_id == jid

    # Index flat envelope must never validate as Recall envelope.
    with pytest.raises(ValidationError):
        RecallTaskEnvelope.model_validate(
            {
                "event_type": "source.ingestion",
                "job_id": str(jid),
                "version": 1,
            }
        )


def test_retry_delay_and_diagnostics_helpers() -> None:
    for attempt in range(1, 12):
        delay = compute_retry_delay_seconds(attempt, base_seconds=5.0, max_seconds=60.0)
        assert 0.0 < delay <= 60.0

    key = delivery_failure_key(message_id="abc", body=b"private-transcript-secret")
    assert "private-transcript-secret" not in key
    assert key.startswith("msg:abc:")
    assert parse_uuid_optional("not-a-uuid") is None
    assert len(sanitize_error_message("a " * 300)) <= 240
