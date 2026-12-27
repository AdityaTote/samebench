"""Evidence-based learning analysis and Markdown memory merge service."""

from __future__ import annotations

import json
import re
from importlib.resources import files
from uuid import UUID

import asyncpg

from src.config import Settings
from src.observability.metrics import RecallMetrics
from src.service.llm import LLMService, TokenUsageRecord
from src.worker.error import AccessDeniedError, MemoryConflictError, TransientTaskError
from src.worker.execution.repository import WorkerRepository
from src.worker.schema import JobClaim, SessionContext, TranscriptTurnRecord
from src.worker.tasks.learning_analysis.repository import (
    LearningAnalysisRepository,
    MemorySnapshot,
)
from src.worker.tasks.learning_analysis.schema import EvidenceObservation, LearningAnalysisOutput
from src.worker.utils import chunk_turns

_PROMPT_TEXT = files("src.worker.tasks.learning_analysis").joinpath("prompt.md").read_text("utf-8")

# Reject trivial acknowledgements as sole evidence for "demonstrated" understanding.
_TRIVIAL_ACK_RE = re.compile(
    r"^(ok(ay)?|yes|yeah|yep|yup|sure|got it|understood|right|"
    r"haan|han|theek hai|thik hai|hmm+|ah+|oh+)[.!?\s]*$",
    re.IGNORECASE,
)
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


class LearningAnalysisService:
    """Runs learning_analysis with evidence validation and optimistic memory merging."""

    def __init__(
        self,
        *,
        settings: Settings,
        pool: asyncpg.Pool,
        llm_service: LLMService,
        metrics: RecallMetrics,
    ) -> None:
        self._settings = settings
        self._pool = pool
        self._llm_service = llm_service
        self._metrics = metrics

    async def run(self, claim: JobClaim) -> None:
        async with self._pool.acquire() as conn:
            ctx = await WorkerRepository.load_session_context(conn, claim.session_id)
            if (
                ctx is None
                or ctx.status != "ended"
                or ctx.workspace_deleted_at is not None
                or ctx.user_deleted_at is not None
                or ctx.user_status != "active"
            ):
                raise AccessDeniedError("Session is no longer eligible for learning analysis")
            turns = await WorkerRepository.load_final_turns(conn, claim.session_id)
            snapshot = await LearningAnalysisRepository.load_memory_snapshot(
                conn,
                user_id=claim.user_id,
                workspace_id=claim.workspace_id,
                session_id=claim.session_id,
            )

        has_user_evidence = any(t.speaker == "user" and t.content.strip() for t in turns)
        if not turns or not has_user_evidence:
            # Never invent memory from an empty call or agent-only monologue.
            await LearningAnalysisRepository.commit_memory_patch(
                self._pool,
                claim=claim,
                snapshot=snapshot,
                new_learning_state_md=None,
                new_notes_md=None,
                new_profile_memory_md=None,
                usages=[],
            )
            return

        turns_by_seq = {t.sequence_no: t for t in turns}
        chunks = chunk_turns(turns, self._settings.llm_chunk_char_limit)
        partials: list[LearningAnalysisOutput] = []
        usages: list[TokenUsageRecord] = []
        for idx, chunk in enumerate(chunks):
            out, usage = await self._analyze_chunk(
                ctx=ctx,
                snapshot=snapshot,
                chunk=chunk,
                call_index=idx,
            )
            partials.append(validate_observations(out, turns_by_seq=turns_by_seq))
            usages.append(usage)

        validated = partials[0] if len(partials) == 1 else _merge_outputs(partials)
        learning_block, notes_block = render_workspace_sections(
            validated,
            session_id=claim.session_id,
            incomplete_coverage=False,
        )
        profile_lines = render_profile_lines(validated, session_id=claim.session_id)
        marker = f"S-{str(claim.session_id)[:8]}"

        # Retry optimistic revision conflicts cleanly without re-calling the LLM.
        current_snapshot = snapshot
        max_retries = self._settings.memory_conflict_max_retries
        for attempt in range(max_retries):
            merged_learning = merge_markdown_block(
                current_snapshot.learning_state_md,
                learning_block,
                marker=marker,
            )
            merged_notes = merge_markdown_block(
                current_snapshot.notes_md,
                notes_block,
                marker=marker,
            )
            merged_profile = merge_profile_lines(
                current_snapshot.profile_memory_md,
                profile_lines,
                marker=marker,
            )
            try:
                await LearningAnalysisRepository.commit_memory_patch(
                    self._pool,
                    claim=claim,
                    snapshot=current_snapshot,
                    new_learning_state_md=merged_learning,
                    new_notes_md=merged_notes,
                    new_profile_memory_md=merged_profile,
                    usages=usages,
                )
                return
            except MemoryConflictError:
                self._metrics.inc_memory_conflict()
                if attempt + 1 >= max_retries:
                    raise TransientTaskError(
                        "MEMORY_CONFLICT_EXHAUSTED",
                        "Exceeded optimistic merge retries for teaching memory",
                    ) from None
                async with self._pool.acquire() as conn:
                    current_snapshot = await LearningAnalysisRepository.load_memory_snapshot(
                        conn,
                        user_id=claim.user_id,
                        workspace_id=claim.workspace_id,
                        session_id=claim.session_id,
                    )

    async def _analyze_chunk(
        self,
        *,
        ctx: SessionContext,
        snapshot: MemorySnapshot,
        chunk: list[TranscriptTurnRecord],
        call_index: int,
    ) -> tuple[LearningAnalysisOutput, TokenUsageRecord]:
        context_payload = {
            "workspace_title": ctx.workspace_title,
            "learning_objective": ctx.learning_objective,
            "explicit_profile_preferences": snapshot.explicit_preferences,
            "existing_workspace_learning_state_md": snapshot.learning_state_md[-4000:],
            "existing_workspace_notes_md": snapshot.notes_md[-4000:],
            "existing_profile_memory_md": snapshot.profile_memory_md[-2000:],
            "session_checkpoint_md": snapshot.session_state_md[-2000:],
        }
        user_content = (
            f"<context_and_memory>\n{json.dumps(context_payload, ensure_ascii=False)}\n"
            f"</context_and_memory>\n\n"
            f"<confirmed_dialogue>\n{_format_dialogue_for_analysis(chunk)}\n</confirmed_dialogue>"
        )
        return await self._llm_service.analyze_learning(
            system_prompt=_PROMPT_TEXT,
            user_content=user_content,
            response_model=LearningAnalysisOutput,
            call_index=call_index,
        )


def sanitize_markdown_text(text: str) -> str:
    """Strip inline HTML and Markdown links so untrusted content renders safely."""
    without_links = _LINK_RE.sub(r"\1", text)
    without_html = _HTML_TAG_RE.sub("", without_links)
    return " ".join(without_html.split()).strip()


def validate_observations(
    output: LearningAnalysisOutput,
    *,
    turns_by_seq: dict[int, TranscriptTurnRecord],
) -> LearningAnalysisOutput:
    """Filter proposed observations strictly against real turns and speaker rules."""

    def _filter(
        items: list[EvidenceObservation],
        *,
        require_user_turn: bool,
        require_substantive_user: bool,
    ) -> list[EvidenceObservation]:
        kept: list[EvidenceObservation] = []
        for item in items:
            valid_seqs = [seq for seq in item.evidence_turns if seq in turns_by_seq]
            if not valid_seqs:
                continue
            if require_user_turn:
                user_turns = [
                    turns_by_seq[seq] for seq in valid_seqs if turns_by_seq[seq].speaker == "user"
                ]
                if not user_turns:
                    continue
                if require_substantive_user and all(
                    _TRIVIAL_ACK_RE.match(t.content.strip()) for t in user_turns
                ):
                    continue
            safe_stmt = sanitize_markdown_text(item.statement)
            if not safe_stmt:
                continue
            kept.append(EvidenceObservation(statement=safe_stmt, evidence_turns=valid_seqs))
        return kept

    return LearningAnalysisOutput(
        topic=sanitize_markdown_text(output.topic) or "Session notes",
        demonstrated=_filter(
            output.demonstrated,
            require_user_turn=True,
            require_substantive_user=True,
        ),
        open_questions=_filter(
            output.open_questions,
            require_user_turn=False,
            require_substantive_user=False,
        ),
        corrected_misconceptions=_filter(
            output.corrected_misconceptions,
            require_user_turn=True,
            require_substantive_user=False,
        ),
        teaching_observations=_filter(
            output.teaching_observations,
            require_user_turn=False,
            require_substantive_user=False,
        ),
        profile_preferences=_filter(
            output.profile_preferences,
            require_user_turn=True,
            require_substantive_user=True,
        ),
    )


def _fmt_evidence(session_ref: str, seqs: list[int]) -> str:
    refs = ", ".join(f"T{seq}" for seq in seqs)
    return f"Evidence {session_ref}, {refs}."


def render_workspace_sections(
    validated: LearningAnalysisOutput,
    *,
    session_id: UUID,
    incomplete_coverage: bool = False,
) -> tuple[str | None, str | None]:
    """Render validated observations into workspace learning_state_md and notes_md blocks."""
    session_ref = f"S-{str(session_id)[:8]}"

    state_parts: list[str] = []
    if validated.demonstrated:
        lines = [
            f"- {item.statement} {_fmt_evidence(session_ref, item.evidence_turns)}"
            for item in validated.demonstrated
        ]
        state_parts.append("### Demonstrated\n" + "\n".join(lines))
    if validated.corrected_misconceptions:
        lines = [
            f"- {item.statement} {_fmt_evidence(session_ref, item.evidence_turns)}"
            for item in validated.corrected_misconceptions
        ]
        state_parts.append("### Corrected misconception\n" + "\n".join(lines))
    if validated.open_questions:
        lines = [
            f"- {item.statement} {_fmt_evidence(session_ref, item.evidence_turns)}"
            for item in validated.open_questions
        ]
        state_parts.append("### Open question\n" + "\n".join(lines))

    learning_block: str | None = None
    if state_parts:
        coverage_note = (
            "\n\n_Incomplete coverage: partial call segment analyzed._"
            if incomplete_coverage
            else ""
        )
        learning_block = f"## {validated.topic}\n\n" + "\n\n".join(state_parts) + coverage_note

    notes_block: str | None = None
    if validated.teaching_observations:
        lines = [
            f"- {item.statement} {_fmt_evidence(session_ref, item.evidence_turns)}"
            for item in validated.teaching_observations
        ]
        notes_block = f"## {validated.topic}\n\n### Teaching observation\n" + "\n".join(lines)

    return learning_block, notes_block


def render_profile_lines(
    validated: LearningAnalysisOutput,
    *,
    session_id: UUID,
) -> list[str]:
    if not validated.profile_preferences:
        return []
    session_ref = f"S-{str(session_id)[:8]}"
    return [
        f"- {item.statement} {_fmt_evidence(session_ref, item.evidence_turns)}"
        for item in validated.profile_preferences
    ]


def merge_markdown_block(existing: str, addition: str | None, *, marker: str) -> str | None:
    """Append a new Markdown block if not already present (idempotent per session marker)."""
    if addition is None:
        return None
    if marker in existing:
        return None
    base = existing.rstrip()
    return f"{base}\n\n{addition}" if base else addition


def merge_profile_lines(existing: str, new_lines: list[str], *, marker: str) -> str | None:
    """Append novel preference bullets without rewriting explicit prior lines."""
    if not new_lines or marker in existing:
        return None
    existing_lower = existing.casefold()
    to_add = [line for line in new_lines if line.casefold() not in existing_lower]
    if not to_add:
        return None
    block = "\n".join(to_add)
    base = existing.rstrip()
    return f"{base}\n\n{block}" if base else block


def _format_dialogue_for_analysis(turns: list[TranscriptTurnRecord]) -> str:
    return "\n".join(f"[T{t.sequence_no} {t.speaker}]: {t.content}" for t in turns)


def _merge_outputs(parts: list[LearningAnalysisOutput]) -> LearningAnalysisOutput:
    return LearningAnalysisOutput(
        topic=parts[0].topic,
        demonstrated=[item for p in parts for item in p.demonstrated][:15],
        open_questions=[item for p in parts for item in p.open_questions][:15],
        corrected_misconceptions=[item for p in parts for item in p.corrected_misconceptions][:15],
        teaching_observations=[item for p in parts for item in p.teaching_observations][:15],
        profile_preferences=[item for p in parts for item in p.profile_preferences][:5],
    )
