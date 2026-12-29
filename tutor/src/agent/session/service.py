import asyncio
import time
from collections.abc import Callable

from src.agent.session.repository import SessionRepository
from src.agent.session.schema import CallError, Claim


class Call:
    def __init__(self, repository: SessionRepository, claim: Claim) -> None:
        self.repository = repository
        self.claim = claim
        self.connected_at: float | None = None
        self.connected = asyncio.Event()
        self.learner_started = False
        self.stopped = asyncio.Event()
        self.lock = asyncio.Lock()
        self.reason: str | None = None
        self.frozen_ms: int | None = None

    def connected_ms(self) -> int:
        if self.frozen_ms is not None:
            return self.frozen_ms
        elapsed = 0 if self.connected_at is None else time.monotonic() - self.connected_at
        prior = self.claim.duration * 1000 + self.claim.remainder_ms
        return min(self.claim.budget * 1000, prior + int(elapsed * 1000))

    def duration(self) -> int:
        return self.connected_ms() // 1000

    def offset_ms(self) -> int:
        return max(self.claim.transcript_offset_ms, self.connected_ms())

    async def activate(self) -> None:
        async with self.lock:
            if self.stopped.is_set() or self.connected_at is not None:
                return
            await self.repository.activate(self.claim)
            self.connected_at = time.monotonic()
            self.connected.set()

    def stop(self, reason: str | None = None) -> None:
        if not self.stopped.is_set():
            self.frozen_ms = self.connected_ms()
            self.reason = reason
            self.stopped.set()

    async def supervise(self) -> None:
        while not self.stopped.is_set():
            if self.duration() >= self.claim.budget:
                self.stop("budget_exhausted")
                return
            try:
                remaining = self.claim.budget * 1000 - self.connected_ms()
                await asyncio.wait_for(self.stopped.wait(), timeout=min(1, remaining / 1000))
            except TimeoutError:
                try:
                    await self.repository.checkpoint(self.claim, *divmod(self.connected_ms(), 1000))
                except CallError as exc:
                    self.stop("access_revoked" if exc.code == "ACCESS_REVOKED" else None)
                    return

    async def settle(self, send: Callable[[dict[str, object]], None]) -> None:
        async with self.lock:
            try:
                if self.reason:
                    await self.repository.finish(self.claim, self.duration(), self.reason)
                    send(
                        {
                            "type": "call.ended",
                            "status": "ended",
                            "reason": self.reason,
                            "duration_seconds": self.duration(),
                        }
                    )
                else:
                    await self.repository.release(self.claim, *divmod(self.connected_ms(), 1000))
            except CallError:
                # Recovery or another lease generation owns the call.
                pass
