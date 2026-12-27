"""Typed domain exceptions and retry classification for Recall."""

from __future__ import annotations


class RecallError(Exception):
    """Base error with a safe machine-readable code and operator message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class InvalidEnvelopeError(RecallError):
    """Raised when a broker message cannot be trusted or decoded."""


class TransientTaskError(RecallError):
    """Retryable failure within the job's remaining attempt budget."""


class PermanentTaskError(RecallError):
    """Non-retryable failure that should settle the job as failed immediately."""


class LeaseLostError(RecallError):
    """Raised when another worker or recovery cycle invalidated the active lease."""

    def __init__(self, message: str = "Job lease is no longer owned by this worker") -> None:
        super().__init__("LEASE_LOST", message)


class AccessDeniedError(RecallError):
    """Raised when session/workspace/user eligibility no longer holds."""

    def __init__(self, message: str = "Session or workspace is no longer eligible") -> None:
        super().__init__("ACCESS_DENIED", message)


class MemoryConflictError(RecallError):
    """Raised when an optimistic memory revision check matched zero rows."""

    def __init__(self, scope: str) -> None:
        super().__init__("MEMORY_CONFLICT", f"Concurrent update conflicted for {scope}")
        self.scope = scope


class ArchiveVerificationError(TransientTaskError):
    """Raised when read-back archive verification does not match expected bytes or metadata."""


class BrokerUnavailableError(RecallError):
    """Raised when RabbitMQ cannot accept operations or loses connection."""

    def __init__(self, message: str) -> None:
        super().__init__("BROKER_DOWN", message)


class UnroutableMessageError(RecallError):
    """Raised when a mandatory publish is returned by the broker."""

    def __init__(self, message: str) -> None:
        super().__init__("UNROUTABLE", message)
