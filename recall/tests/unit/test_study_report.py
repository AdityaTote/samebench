"""Unit tests for study report parsing, chunking, and citation verification."""

from __future__ import annotations

from uuid import uuid4

import pytest

from src.core.llm import extract_json_object
from src.worker.error import TransientTaskError
from src.worker.schema import TranscriptTurnRecord
from src.worker.tasks.study_report.schema import SourceReference, StudyReportOutput
from src.worker.tasks.study_report.service import filter_verified_references
from src.worker.utils import chunk_turns


def test_extract_json_object_strips_fences() -> None:
    parsed = extract_json_object('```json\n{"title": "Cache aside", "summary": "Short"}\n```')
    assert parsed["title"] == "Cache aside"

    with pytest.raises(TransientTaskError):
        extract_json_object("no json here")


def test_study_report_deduplicates_bullets_and_verifies_refs() -> None:
    valid_src = uuid4()
    other_src = uuid4()
    deleted_src = uuid4()

    report = StudyReportOutput(
        title="  Cache-aside and stale reads  ",
        summary="  We traced a write while a cached copy stayed live. ",
        key_points=["Invalidate on write", "  invalidate on write  ", ""],
        source_references=[
            SourceReference(source_id=valid_src, version=1, page=4),
            SourceReference(source_id=other_src, version=1, page=1),  # never cited in turns
            SourceReference(source_id=deleted_src, version=1, page=2),  # deleted in DB
        ],
    )
    assert report.title == "Cache-aside and stale reads"
    assert report.key_points == ["Invalidate on write"]

    verified = filter_verified_references(
        report.source_references,
        cited_in_turns={(valid_src, 1), (deleted_src, 1)},
        valid_in_db={(valid_src, 1)},
    )
    assert len(verified) == 1
    assert verified[0].source_id == valid_src


def test_chunk_turns_splits_at_turn_boundaries() -> None:
    turns = [
        TranscriptTurnRecord(
            id=uuid4(),
            sequence_no=i,
            speaker="user" if i % 2 else "agent",
            content="x" * 200,
            start_ms=i * 1000,
            end_ms=i * 1000 + 500,
            interrupted=False,
            citations=[],
        )
        for i in range(1, 6)
    ]
    chunks = chunk_turns(turns, max_chars=700)
    assert len(chunks) == 3
    assert [t.sequence_no for c in chunks for t in c] == [1, 2, 3, 4, 5]
