"""Deterministic UTF-8 JSON archival with conditional upload and read-back verification."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID

import asyncpg

from src.config import Settings
from src.core.storage import StorageClientProtocol
from src.observability.metrics import RecallMetrics
from src.worker.error import AccessDeniedError, ArchiveVerificationError, PermanentTaskError
from src.worker.execution.repository import WorkerRepository
from src.worker.schema import JobClaim, TranscriptTurnRecord
from src.worker.tasks.archive_transcript.repository import ArchiveTranscriptRepository

FORMAT_VERSION = 1


class ArchiveTranscriptService:
    """Executes one archive_transcript job without holding a DB connection across S3 I/O."""

    def __init__(
        self,
        *,
        settings: Settings,
        pool: asyncpg.Pool,
        storage: StorageClientProtocol,
        metrics: RecallMetrics,
    ) -> None:
        self._settings = settings
        self._pool = pool
        self._storage = storage
        self._metrics = metrics

    async def run(self, claim: JobClaim) -> None:
        # Short read phase; connection returns to pool before S3 calls.
        async with self._pool.acquire() as conn:
            ctx = await WorkerRepository.load_session_context(conn, claim.session_id)
            if (
                ctx is None
                or ctx.status != "ended"
                or ctx.workspace_deleted_at is not None
                or ctx.user_deleted_at is not None
                or ctx.user_status != "active"
            ):
                raise AccessDeniedError("Session is no longer eligible for transcript archiving")
            final_count, non_final_count = await WorkerRepository.count_turns_by_finality(
                conn, claim.session_id
            )
            if non_final_count > 0:
                raise PermanentTaskError(
                    "UNRESOLVED_TURNS",
                    "Cannot archive session containing non-final turns",
                )
            if final_count == 0:
                raise PermanentTaskError(
                    "EMPTY_SESSION",
                    "Cannot archive session without confirmed dialogue",
                )
            turns = await WorkerRepository.load_final_turns(conn, claim.session_id)

        payload, checksum = serialize_archive(claim.session_id, turns)
        size_bytes = len(payload)
        if size_bytes > self._settings.archive_max_bytes:
            raise PermanentTaskError(
                "ARCHIVE_TOO_LARGE",
                "Serialized transcript exceeds archive_max_bytes",
            )
        object_key = f"transcripts/{claim.session_id}/v{FORMAT_VERSION}/{checksum}.json"

        created, version_id = await self._storage.put_if_absent(key=object_key, body=payload)
        stored = await self._storage.get_object(
            key=object_key,
            max_bytes=self._settings.archive_max_bytes,
        )
        try:
            verify_archive_bytes(
                body=stored.body,
                expected_session_id=claim.session_id,
                expected_checksum=checksum,
                expected_size=size_bytes,
                expected_turn_count=len(turns),
            )
        except ArchiveVerificationError:
            self._metrics.inc_archive_mismatch()
            raise

        await ArchiveTranscriptRepository.commit_archive(
            self._pool,
            claim=claim,
            object_key=object_key,
            object_version=version_id or stored.object_version,
            format_version=FORMAT_VERSION,
            size_bytes=size_bytes,
            checksum=checksum,
            turn_count=len(turns),
            uploaded_new=created,
        )


def serialize_archive(session_id: UUID, turns: list[TranscriptTurnRecord]) -> tuple[bytes, str]:
    """Serialize finalized turns into deterministic UTF-8 JSON and compute SHA-256 hex digest."""
    ordered = sorted(turns, key=lambda t: t.sequence_no)
    document = {
        "format_version": FORMAT_VERSION,
        "session_id": str(session_id),
        "turns": [
            {
                "id": str(t.id),
                "sequence_no": t.sequence_no,
                "speaker": t.speaker,
                "content": t.content,
                "start_ms": t.start_ms,
                "end_ms": t.end_ms,
                "interrupted": t.interrupted,
                "citations": t.citations,
            }
            for t in ordered
        ],
    }
    raw = json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode(
        "utf-8"
    )
    checksum = hashlib.sha256(raw).hexdigest()
    return raw, checksum


def verify_archive_bytes(
    *,
    body: bytes,
    expected_session_id: UUID,
    expected_checksum: str,
    expected_size: int,
    expected_turn_count: int,
) -> None:
    """Verify stored archive bytes, checksum, format version, session ID, and turn count."""
    if len(body) != expected_size:
        raise ArchiveVerificationError(
            "ARCHIVE_SIZE_MISMATCH",
            "Read-back archive byte length did not match export",
        )
    actual_checksum = hashlib.sha256(body).hexdigest()
    if actual_checksum != expected_checksum:
        raise ArchiveVerificationError(
            "ARCHIVE_CHECKSUM_MISMATCH",
            "Read-back archive SHA-256 checksum did not match export",
        )
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArchiveVerificationError(
            "ARCHIVE_CORRUPT_JSON",
            "Read-back archive could not be decoded as UTF-8 JSON",
        ) from exc
    if not isinstance(parsed, dict):
        raise ArchiveVerificationError(
            "ARCHIVE_INVALID_SHAPE", "Read-back archive root must be a JSON object"
        )
    if parsed.get("format_version") != FORMAT_VERSION:
        raise ArchiveVerificationError(
            "ARCHIVE_VERSION_MISMATCH", "Read-back archive format_version mismatch"
        )
    if parsed.get("session_id") != str(expected_session_id):
        raise ArchiveVerificationError(
            "ARCHIVE_SESSION_MISMATCH", "Read-back archive session_id mismatch"
        )
    turns = parsed.get("turns")
    if not isinstance(turns, list) or len(turns) != expected_turn_count:
        raise ArchiveVerificationError(
            "ARCHIVE_TURN_COUNT_MISMATCH", "Read-back archive turn count mismatch"
        )
