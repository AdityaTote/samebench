"""Unit tests for deterministic transcript archive serialization and verification."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest

from src.worker.error import ArchiveVerificationError
from src.worker.schema import TranscriptTurnRecord
from src.worker.tasks.archive_transcript.service import serialize_archive, verify_archive_bytes


def _sample_turns() -> list[TranscriptTurnRecord]:
    return [
        TranscriptTurnRecord(
            id=uuid4(),
            sequence_no=2,
            speaker="agent",
            content="The old price can remain in the cache.",
            start_ms=1400,
            end_ms=3410,
            interrupted=True,
            citations=[{"source_id": str(uuid4()), "version": 1, "page": 4}],
        ),
        TranscriptTurnRecord(
            id=uuid4(),
            sequence_no=1,
            speaker="user",
            content="What happens after a DB update?",
            start_ms=100,
            end_ms=1200,
            interrupted=False,
            citations=[],
        ),
    ]


def test_serialize_archive_is_deterministic_and_ordered() -> None:
    sid = uuid4()
    turns = _sample_turns()
    raw_a, sum_a = serialize_archive(sid, turns)
    raw_b, sum_b = serialize_archive(sid, list(reversed(turns)))
    assert raw_a == raw_b
    assert sum_a == sum_b
    assert len(sum_a) == 64

    decoded = json.loads(raw_a.decode("utf-8"))
    assert decoded["format_version"] == 1
    assert decoded["session_id"] == str(sid)
    assert [t["sequence_no"] for t in decoded["turns"]] == [1, 2]
    assert decoded["turns"][1]["interrupted"] is True

    verify_archive_bytes(
        body=raw_a,
        expected_session_id=sid,
        expected_checksum=sum_a,
        expected_size=len(raw_a),
        expected_turn_count=2,
    )


def test_verify_archive_rejects_corruption() -> None:
    sid = uuid4()
    turns = _sample_turns()
    raw, checksum = serialize_archive(sid, turns)

    with pytest.raises(ArchiveVerificationError, match="byte length"):
        verify_archive_bytes(
            body=raw + b" ",
            expected_session_id=sid,
            expected_checksum=checksum,
            expected_size=len(raw),
            expected_turn_count=2,
        )

    with pytest.raises(ArchiveVerificationError, match="checksum"):
        verify_archive_bytes(
            body=raw,
            expected_session_id=sid,
            expected_checksum="0" * 64,
            expected_size=len(raw),
            expected_turn_count=2,
        )

    with pytest.raises(ArchiveVerificationError, match="session_id"):
        verify_archive_bytes(
            body=raw,
            expected_session_id=uuid4(),
            expected_checksum=checksum,
            expected_size=len(raw),
            expected_turn_count=2,
        )

    with pytest.raises(ArchiveVerificationError, match="turn count"):
        verify_archive_bytes(
            body=raw,
            expected_session_id=sid,
            expected_checksum=checksum,
            expected_size=len(raw),
            expected_turn_count=3,
        )
