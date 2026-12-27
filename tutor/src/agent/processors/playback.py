import asyncio
from collections.abc import Callable
from uuid import uuid4

from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMFullResponseStartFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from src.agent.session.service import Call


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
            if response_id != self.response_id or not self.confirmed < segment <= len(self.pending):
                return
            text = " ".join(self.pending[self.confirmed : segment]).strip()
            if text:
                offset = self.call.duration() * 1000
                self.last_confirmed_sequence = await self.call.repository.append_turn(
                    self.call.claim, "agent", text, offset, offset, citations=self.citations
                )
            if response_id == self.response_id:
                self.confirmed = segment
