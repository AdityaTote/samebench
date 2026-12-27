"""Independent study report synthesis service (conversation_synthesis)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from importlib.resources import files
from uuid import UUID

import asyncpg

from src.config import Settings
from src.observability.metrics import RecallMetrics
from src.service.llm import LLMService, TokenUsageRecord
from src.worker.error import AccessDeniedError, PermanentTaskError
from src.worker.execution.repository import WorkerRepository
from src.worker.schema import JobClaim, SessionContext, TranscriptTurnRecord
from src.worker.tasks.study_report.repository import StudyReportRepository
from src.worker.tasks.study_report.schema import SourceReference, StudyReportOutput
from src.worker.utils import chunk_turns

_PROMPT_TEXT = files("src.worker.tasks.study_report").joinpath("prompt.md").read_text("utf-8")


class StudyReportService:
    """Runs conversation_synthesis independently from PostgreSQL finalized turns."""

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
                raise AccessDeniedError("Session is no longer eligible for study report synthesis")
            turns = await WorkerRepository.load_final_turns(conn, claim.session_id)

        if not turns:
            raise PermanentTaskError(
                "EMPTY_SESSION",
                "Cannot synthesize report without confirmed dialogue",
            )

        chunks = chunk_turns(turns, self._settings.llm_chunk_char_limit)
        usages: list[TokenUsageRecord] = []
        call_index = 0

        if len(chunks) == 1:
            report, usage = await self._synthesize_chunk(
                ctx=ctx,
                body=_format_turn_lines(chunks[0]),
                call_index=call_index,
            )
            usages.append(usage)
        else:
            partials: list[StudyReportOutput] = []
            for idx, chunk in enumerate(chunks, start=1):
                part, usage = await self._synthesize_chunk(
                    ctx=ctx,
                    body=_format_turn_lines(chunk),
                    call_index=call_index,
                    note=f"Segment {idx} of {len(chunks)}",
                )
                partials.append(part)
                usages.append(usage)
                call_index += 1

            merged_input = json.dumps(
                [p.model_dump(mode="json") for p in partials],
                ensure_ascii=False,
            )
            report, merge_usage = await self._synthesize_chunk(
                ctx=ctx,
                body=merged_input,
                call_index=call_index,
                note=(
                    f"Merge these {len(partials)} segment reports into one cohesive study report "
                    "without duplicating bullets or dropping unresolved questions."
                ),
            )
            usages.append(merge_usage)

        cited_editions = _extract_cited_editions(turns)
        candidate_pairs = list(cited_editions)
        async with self._pool.acquire() as conn:
            valid_editions = await StudyReportRepository.load_valid_source_editions(
                conn,
                workspace_id=claim.workspace_id,
                candidates=candidate_pairs,
            )
        verified_refs = filter_verified_references(
            report.source_references,
            cited_in_turns=cited_editions,
            valid_in_db=valid_editions,
        )

        await StudyReportRepository.commit_report(
            self._pool,
            claim=claim,
            report=report,
            verified_refs=verified_refs,
            usages=usages,
        )
        if ctx.ended_at is not None:
            latency = max(0.0, (datetime.now(UTC) - ctx.ended_at).total_seconds())
            self._metrics.time_to_report_seconds.labels(worker="recall").observe(latency)

    async def _synthesize_chunk(
        self,
        *,
        ctx: SessionContext,
        body: str,
        call_index: int,
        note: str | None = None,
    ) -> tuple[StudyReportOutput, TokenUsageRecord]:
        return await self._llm_service.synthesize_report(
            system_prompt=_PROMPT_TEXT,
            user_content=_build_user_message(ctx, body, note=note),
            response_model=StudyReportOutput,
            call_index=call_index,
        )


def _format_turn_lines(turns: list[TranscriptTurnRecord]) -> str:
    lines: list[str] = []
    for t in turns:
        cit = f" citations={json.dumps(t.citations, ensure_ascii=False)}" if t.citations else ""
        intr = " [interrupted]" if t.interrupted else ""
        lines.append(f"[T{t.sequence_no} {t.speaker}{intr}]{cit}: {t.content}")
    return "\n".join(lines)


def _extract_cited_editions(turns: list[TranscriptTurnRecord]) -> set[tuple[UUID, int]]:
    cited: set[tuple[UUID, int]] = set()
    for turn in turns:
        for raw in turn.citations:
            if not isinstance(raw, dict):
                continue
            sid = raw.get("source_id")
            ver = raw.get("version")
            if isinstance(sid, str) and isinstance(ver, int) and ver >= 1:
                try:
                    cited.add((UUID(sid), ver))
                except ValueError:
                    continue
    return cited


def filter_verified_references(
    proposed: list[SourceReference],
    *,
    cited_in_turns: set[tuple[UUID, int]],
    valid_in_db: set[tuple[UUID, int]],
) -> list[SourceReference]:
    """Keep only references that were both cited in confirmed turns and still valid in DB."""
    verified: list[SourceReference] = []
    seen: set[tuple[object, ...]] = set()
    for ref in proposed:
        pair = (ref.source_id, ref.version)
        if pair not in cited_in_turns or pair not in valid_in_db:
            continue
        key = (ref.source_id, ref.version, ref.page, ref.section, ref.timestamp_ms)
        if key in seen:
            continue
        seen.add(key)
        verified.append(ref)
    return verified


def _build_user_message(ctx: SessionContext, body: str, *, note: str | None = None) -> str:
    header = {
        "workspace_title": ctx.workspace_title,
        "learning_objective": ctx.learning_objective,
        "preferred_language": ctx.preferred_language,
        "note": note,
    }
    return (
        f"<lesson_context>\n{json.dumps(header, ensure_ascii=False)}\n</lesson_context>\n\n"
        f"<confirmed_dialogue>\n{body}\n</confirmed_dialogue>"
    )
