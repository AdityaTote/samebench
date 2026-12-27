"""Unit tests for evidence validation, sanitization, and idempotent Markdown merging."""

from __future__ import annotations

from uuid import uuid4

from src.worker.schema import TranscriptTurnRecord
from src.worker.tasks.learning_analysis.schema import EvidenceObservation, LearningAnalysisOutput
from src.worker.tasks.learning_analysis.service import (
    merge_markdown_block,
    merge_profile_lines,
    render_profile_lines,
    render_workspace_sections,
    validate_observations,
)


def _turn(seq: int, speaker: str, content: str) -> TranscriptTurnRecord:
    return TranscriptTurnRecord(
        id=uuid4(),
        sequence_no=seq,
        speaker=speaker,  # type: ignore[arg-type]
        content=content,
        start_ms=seq * 1000,
        end_ms=seq * 1000 + 500,
        interrupted=False,
        citations=[],
    )


def test_validate_observations_enforces_real_learner_evidence() -> None:
    turns = {
        1: _turn(1, "agent", "Cache-aside reads cache first then DB."),
        2: _turn(2, "user", "Okay"),
        3: _turn(3, "user", "So if DB updates to 120, the cache can still serve 100 until TTL."),
        4: _turn(4, "user", "Please give me time to answer before giving hints."),
    }
    raw = LearningAnalysisOutput(
        topic="Cache-aside <script>alert(1)</script>",
        demonstrated=[
            EvidenceObservation(statement="Understands cache-aside from T1", evidence_turns=[1]),
            EvidenceObservation(statement="Agreed with okay", evidence_turns=[2]),
            EvidenceObservation(
                statement="Predicted stale 100 read [docs](https://evil.example)",
                evidence_turns=[3],
            ),
            EvidenceObservation(statement="Hallucinated turn", evidence_turns=[99]),
        ],
        profile_preferences=[
            EvidenceObservation(statement="Wait before giving hints", evidence_turns=[4]),
            EvidenceObservation(statement="Agent claimed preference", evidence_turns=[1]),
        ],
    )
    validated = validate_observations(raw, turns_by_seq=turns)
    assert "<script>" not in validated.topic
    assert len(validated.demonstrated) == 1
    assert "https://evil.example" not in validated.demonstrated[0].statement
    assert validated.demonstrated[0].evidence_turns == [3]
    assert len(validated.profile_preferences) == 1
    assert validated.profile_preferences[0].evidence_turns == [4]


def test_render_and_merge_are_idempotent() -> None:
    sid = uuid4()
    marker = f"S-{str(sid)[:8]}"
    validated = LearningAnalysisOutput(
        topic="Cache-aside",
        demonstrated=[EvidenceObservation(statement="Predicted stale read.", evidence_turns=[3])],
        teaching_observations=[
            EvidenceObservation(statement="Try two concurrent writes next.", evidence_turns=[3])
        ],
        profile_preferences=[
            EvidenceObservation(statement="Give wait time before hints.", evidence_turns=[4])
        ],
    )
    learning_block, notes_block = render_workspace_sections(validated, session_id=sid)
    assert learning_block is not None and marker in learning_block
    assert notes_block is not None and marker in notes_block

    first = merge_markdown_block("# Existing", learning_block, marker=marker)
    assert first is not None and "# Existing" in first and "Cache-aside" in first
    # Re-applying the same session marker is a no-op.
    assert merge_markdown_block(first, learning_block, marker=marker) is None

    prof_lines = render_profile_lines(validated, session_id=sid)
    prof_first = merge_profile_lines("", prof_lines, marker=marker)
    assert prof_first is not None
    assert merge_profile_lines(prof_first, prof_lines, marker=marker) is None
