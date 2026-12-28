import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

import structlog
from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    TextFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from src.agent.processors.sarvam_playback import SynthesisCompletedFrame
from src.agent.session.service import Call

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class Segment:
    text: str
    start_ms: int
    end_ms: int
    citations: list[dict[str, object]]
    ssrc: int
    rtp_timestamp: int


class Playback(FrameProcessor):
    """Only commit speech whose audio boundary the current peer acknowledges."""

    def __init__(
        self,
        call: Call,
        send: Callable[[dict[str, object]], None],
        boundary: Callable[[], tuple[int, int, int] | None],
    ):
        super().__init__()
        self.call = call
        self.send = send
        self.boundary = boundary
        self.response_id = str(uuid4())
        self.lock = asyncio.Lock()
        self.pending: list[Segment] = []
        self.confirmed = 0
        self.acknowledged = 0
        self.last_confirmed_sequence: int | None = None
        self.citations: list[dict[str, object]] = []
        self.texts: dict[str, list[str]] = {}
        self.audio_starts: dict[str, int] = {}
        self.audio_context: str | None = None
        self.audio_start_rtp: tuple[int, int, int] | None = None
        self.seen_segments: set[int] = set()
        self.accepting = False
        self.response_open = False
        self.unconfirmed_tail = False
        self.closed = False

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM:
            async with self.lock:
                if isinstance(frame, InterruptionFrame):
                    await self._reset(interrupted=True)
                elif isinstance(frame, LLMFullResponseStartFrame):
                    self.accepting = True
                    self.response_open = True
                elif isinstance(frame, LLMFullResponseEndFrame):
                    self.response_open = False
                elif self.accepting and not self.call.stopped.is_set():
                    if isinstance(frame, TTSTextFrame) and frame.will_be_spoken:
                        segment_id = frame.segment_id if frame.segment_id is not None else frame.id
                        if frame.context_id and segment_id not in self.seen_segments:
                            self.seen_segments.add(segment_id)
                            self.texts.setdefault(frame.context_id, []).append(frame.text)
                    elif isinstance(frame, TTSStartedFrame):
                        self.audio_context = frame.context_id
                        self.audio_start_rtp = self.boundary()
                    elif isinstance(frame, TTSAudioRawFrame) and self.audio_context:
                        self.audio_starts.setdefault(self.audio_context, self.call.offset_ms())
                    elif (
                        isinstance(frame, TTSStoppedFrame)
                        and frame.context_id
                        and frame.context_id == self.audio_context
                    ):
                        self._offer_segment(
                            frame.context_id, isinstance(frame, SynthesisCompletedFrame)
                        )
                        self.audio_context = None
                        self.audio_start_rtp = None
        # Pipecat must still process tool call/result frames, but its text
        # aggregator does not have the browser playback boundary.
        if direction == FrameDirection.DOWNSTREAM and isinstance(frame, TextFrame):
            frame.append_to_context = False
        await self.push_frame(frame, direction)

    def _offer_segment(self, context_id: str, completed: bool) -> None:
        text = " ".join(self.texts.pop(context_id, [])).strip()
        start = self.audio_starts.pop(context_id, None)
        # A cumulative acknowledgement can only settle a contiguous prefix.
        # A later sentence cannot repair a missing boundary in this response.
        if self.unconfirmed_tail:
            return
        # Sarvam emits one completion event per flushed synthesis context. Its
        # individual text frames do not identify the corresponding audio end.
        if not completed or not text or start is None:
            self.unconfirmed_tail = True
            return
        boundary = self.boundary()
        if (
            boundary is None
            or self.audio_start_rtp is None
            or self.audio_start_rtp[0] != boundary[0]
        ):
            self.unconfirmed_tail = True
            return
        if len(self.pending) >= 256:
            self.unconfirmed_tail = True
            self.call.stop("playback_overflow")
            return
        ssrc, _, timestamp = boundary
        self.pending.append(
            Segment(text, start, self.call.offset_ms(), list(self.citations), ssrc, timestamp)
        )
        self.send(
            {
                "type": "playback.segment",
                "response_id": self.response_id,
                "segment": len(self.pending),
                "text": text,
                "ssrc": ssrc,
                "rtp_timestamp": timestamp,
                "start_rtp_timestamp": self.audio_start_rtp[1],
            }
        )

    async def _reset(self, *, interrupted: bool) -> None:
        await self._commit_acknowledged()
        if (
            interrupted
            and self.last_confirmed_sequence is not None
            and (
                self.confirmed < len(self.pending)
                or self.response_open
                or self.unconfirmed_tail
                or self.texts
                or self.audio_context is not None
            )
        ):
            await self.call.repository.mark_interrupted(
                self.call.claim, self.last_confirmed_sequence
            )
        if self.pending:
            self.send({"type": "playback.cancel", "response_id": self.response_id})
        self.response_id = str(uuid4())
        self.pending.clear()
        self.texts.clear()
        self.audio_starts.clear()
        self.audio_context = None
        self.audio_start_rtp = None
        self.seen_segments.clear()
        self.confirmed = 0
        self.acknowledged = 0
        self.last_confirmed_sequence = None
        self.accepting = False
        self.response_open = False
        self.unconfirmed_tail = False

    async def user_turn(self, text: str) -> None:
        async with self.lock:
            if self.closed:
                return
            await self._reset(interrupted=True)
            offset = self.call.offset_ms()
            await self.call.repository.append_turn(self.call.claim, "user", text, offset, offset)
            self.citations = []

    async def progress(self, response_id: str, segment: int, ssrc: int, timestamp: int) -> None:
        async with self.lock:
            if self.closed or response_id != self.response_id:
                return
            if not self.confirmed < segment <= len(self.pending):
                return
            target = self.pending[segment - 1]
            if ssrc != target.ssrc or (timestamp - target.rtp_timestamp) % (2**32) >= 2**31:
                return
            self.acknowledged = max(self.acknowledged, segment)
            await self._commit_acknowledged()

    async def _commit_acknowledged(self) -> None:
        if self.acknowledged <= self.confirmed:
            return
        # Write the whole settled prefix with a stable response UUID. Retrying
        # a successful but unobserved commit extends the same database row.
        segments = self.pending[: self.acknowledged]
        citations: list[dict[str, object]] = []
        for item in segments:
            for citation in item.citations:
                if citation not in citations:
                    citations.append(citation)
        self.last_confirmed_sequence = await self.call.repository.save_confirmed_agent(
            self.call.claim,
            UUID(self.response_id),
            " ".join(item.text for item in segments),
            segments[0].start_ms,
            segments[-1].end_ms,
            citations,
        )
        self.confirmed = self.acknowledged
        logger.info(
            "playback_progress_confirmed",
            session_id=str(self.call.claim.session_id),
            response_id=self.response_id,
            segment=self.confirmed,
        )

    async def settle(self) -> None:
        async with self.lock:
            self.closed = True
            await self._reset(interrupted=True)
