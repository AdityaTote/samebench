"""Unit tests for study report parsing, chunking, and citation verification."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
import structlog.testing
from pydantic import SecretStr

from src.config import Settings
from src.core.llm import LLMClient, extract_json_object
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


def test_detailed_notes_normalizes_double_escaped_newlines() -> None:
    escaped = "## Inference Layer\\n- **Scope**: Applied AI\\n\\n## KV Cache\\n- Local memory"
    report = StudyReportOutput(
        title="Inference",
        summary="Covered inference basics.",
        detailed_notes_md=escaped,
    )
    assert report.detailed_notes_md == (
        "## Inference Layer\n- **Scope**: Applied AI\n\n## KV Cache\n- Local memory"
    )

    with_real_newlines = "## Formatting\n- Use `\\n` to start a new line."
    unchanged_real = StudyReportOutput(
        title="Formatting",
        summary="Covered newline escape.",
        detailed_notes_md=with_real_newlines,
    )
    assert unchanged_real.detailed_notes_md == with_real_newlines

    single_line_literal = "Use `\\n` to separate lines in strings."
    unchanged_literal = StudyReportOutput(
        title="Escapes",
        summary="Covered string literals.",
        detailed_notes_md=single_line_literal,
    )
    assert unchanged_literal.detailed_notes_md == single_line_literal

    crlf_escaped = StudyReportOutput(
        title="CRLF",
        summary="Covered escaped CRLF.",
        detailed_notes_md="## Heading\\r\\n- Bullet\\r\\n\\r\\nBody",
    )
    assert crlf_escaped.detailed_notes_md == "## Heading\n- Bullet\n\nBody"

    empty_notes = StudyReportOutput(
        title="Short",
        summary="No notes.",
        detailed_notes_md=None,
    )
    assert empty_notes.detailed_notes_md is None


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


@pytest.mark.asyncio
async def test_llm_client_logs_safe_metadata_on_empty_content() -> None:
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"x-request-id": "req-123"},
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {
                            "content": "",
                            "reasoning_content": "private-reasoning-text-must-not-log",
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 500,
                    "completion_tokens": 8192,
                    "completion_tokens_details": {"reasoning_tokens": 8192},
                },
            },
        )

    settings = Settings(llm_api_key=SecretStr("test-key"))  # pyright: ignore[reportCallIssue]
    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http:
        client = LLMClient(http, settings)
        with (
            structlog.testing.capture_logs() as logs,
            pytest.raises(TransientTaskError, match="empty"),
        ):
            await client.complete_json(
                system_prompt="sys",
                user_content="user",
                model="sarvam-105b",
                temperature=0.6,
                reasoning_effort="medium",
                max_tokens=8192,
            )

    assert len(logs) == 1
    entry = logs[0]
    assert entry["event"] == "llm_empty_response"
    assert entry["finish_reason"] == "length"
    assert entry["has_reasoning_content"] is True
    assert entry["reasoning_tokens"] == 8192
    assert entry["request_id"] == "req-123"
    assert "private-reasoning-text-must-not-log" not in str(entry)
