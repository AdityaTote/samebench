"""Shared stateless helpers for Recall worker modules."""

from __future__ import annotations

import hashlib
import random
from uuid import UUID

from src.worker.schema import TranscriptTurnRecord


def compute_retry_delay_seconds(
    attempt: int,
    *,
    base_seconds: float,
    max_seconds: float,
) -> float:
    """Exponential backoff with bounded jitter."""
    exp = min(max(attempt - 1, 0), 8)
    raw = min(max_seconds, base_seconds * (2**exp))
    return min(max_seconds, raw + random.uniform(0.0, raw * 0.25))


def sanitize_error_message(message: str, limit: int = 240) -> str:
    """Keep persisted diagnostics short and single-line."""
    collapsed = " ".join(message.split())
    return collapsed[:limit] or "Unspecified worker error"


def parse_uuid_optional(raw: str | None) -> UUID | None:
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError:
        return None


def delivery_failure_key(*, message_id: str | None, body: bytes) -> str:
    """Stable sanitized fingerprint for invalid deliveries without storing raw body."""
    digest = hashlib.sha256(body).hexdigest()[:16]
    if message_id:
        return f"msg:{message_id[:64]}:{digest}"
    return f"body:{digest}"


def chunk_turns(
    turns: list[TranscriptTurnRecord],
    max_chars: int,
) -> list[list[TranscriptTurnRecord]]:
    """Split turns at turn boundaries so each LLM request stays within context budget."""
    chunks: list[list[TranscriptTurnRecord]] = []
    current: list[TranscriptTurnRecord] = []
    current_len = 0
    for turn in turns:
        turn_len = len(turn.content) + 120
        if current and current_len + turn_len > max_chars:
            chunks.append(current)
            current = []
            current_len = 0
        current.append(turn)
        current_len += turn_len
    if current:
        chunks.append(current)
    return chunks
