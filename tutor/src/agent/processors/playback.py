import asyncio
from collections.abc import Callable
from uuid import uuid4

import structlog
from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMFullResponseStartFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from src.agent.session.service import Call

logger = structlog.get_logger(__name__)


class Playback(FrameProcessor):
    """Retain only segments acknowledged by the current peer."""

    def __init__(self, call: Call, send: Callable[[dict[str, object]], None]):
        super().__init__()
        self.call = call
        self.send = send
        self.response_id = str(uuid4())
        self.pending: list[str] = []
        self.confirmed = 0
        self.lock = asyncio.Lock()
        self.last_confirmed_sequence: int | None = None
        self.seen_segments: set[int] = set()
        self.citations: list[dict[str, object]] = []

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        async with self.lock:
            if direction == FrameDirection.DOWNSTREAM:
                if isinstance(frame, (LLMFullResponseStartFrame, InterruptionFrame)):
                    if isinstance(frame, InterruptionFrame):
                        logger.info(
                            "interruption_frame",
                            session_id=str(self.call.claim.session_id),
                            response_id=self.response_id,
                            pending_count=len(self.pending),
                            confirmed_count=self.confirmed,
                            had_confirmed_sequence=self.last_confirmed_sequence is not None,
                        )
                        if self.last_confirmed_sequence is not None:
                            await self.call.repository.mark_interrupted(
                                self.call.claim, self.last_confirmed_sequence
                            )
                        self.send({"type": "playback.cancel", "response_id": self.response_id})
                    self.response_id = str(uuid4())
                    self.pending.clear()
                    self.seen_segments.clear()
                    self.confirmed = 0
                    self.last_confirmed_sequence = None
                elif isinstance(frame, TTSTextFrame) and frame.will_be_spoken:
                    if frame.segment_id is not None and frame.segment_id in self.seen_segments:
                        await self.push_frame(frame, direction)
                        return
                    if frame.segment_id is not None:
                        self.seen_segments.add(frame.segment_id)
                    if len(self.pending) >= 256:
                        self.call.stop("playback_overflow")
                    else:
                        self.pending.append(frame.text)
                        self.send(
                            {
                                "type": "playback.segment",
                                "response_id": self.response_id,
                                "segment": len(self.pending),
                                "text": frame.text,
                            }
                        )
        await self.push_frame(frame, direction)

    async def progress(self, response_id: str, segment: int) -> None:
        async with self.lock:
            if response_id != self.response_id:
                logger.info(
                    "playback_progress_ignored",
                    session_id=str(self.call.claim.session_id),
                    reason="stale_response_id",
                    response_id=response_id,
                    active_response_id=self.response_id,
                    segment=segment,
                    pending_count=len(self.pending),
                    confirmed_count=self.confirmed,
                )
                return
            if segment <= self.confirmed:
                logger.debug(
                    "playback_progress_ignored",
                    session_id=str(self.call.claim.session_id),
                    reason="already_confirmed",
                    response_id=response_id,
                    segment=segment,
                    pending_count=len(self.pending),
                    confirmed_count=self.confirmed,
                )
                return
            if segment > len(self.pending):
                logger.info(
                    "playback_progress_ignored",
                    session_id=str(self.call.claim.session_id),
                    reason="out_of_range",
                    response_id=response_id,
                    segment=segment,
                    pending_count=len(self.pending),
                    confirmed_count=self.confirmed,
                )
                return
            text = " ".join(self.pending[self.confirmed : segment]).strip()
            if text:
                offset = self.call.duration() * 1000
                self.last_confirmed_sequence = await self.call.repository.append_turn(
                    self.call.claim, "agent", text, offset, offset, citations=self.citations
                )
            if response_id == self.response_id:
                self.confirmed = segment
                logger.info(
                    "playback_progress_confirmed",
                    session_id=str(self.call.claim.session_id),
                    response_id=response_id,
                    segment=segment,
                    has_text=bool(text),
                )
