import asyncio
from dataclasses import dataclass
from uuid import uuid4

from pipecat.frames.frames import (
    AggregatedTextFrame,
    ErrorFrame,
    Frame,
    InterruptionFrame,
    TTSStoppedFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.utils.context.word_timestamp_tracker import WordTimestamp


@dataclass
class SynthesisCompletedFrame(TTSStoppedFrame):
    """A stop reported by the provider, as opposed to a synthetic idle timeout."""


class ConfirmableSarvamTTS(SarvamTTSService):
    """Flush each SDK-aggregated sentence so it has a real audio boundary.

    Sarvam's audio stream does not label individual sentences or provide word
    timestamps. Keep only one synthesis context outstanding on its WebSocket,
    otherwise a completion event cannot be associated with the correct text.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._segment_id: str | None = None
        self._segment_done = asyncio.Event()
        self._segment_failed = False
        self._provider_finished = False

    async def _handle_aggregated_text(
        self, src_frame: AggregatedTextFrame, context_id: str | None = None
    ):
        # Explicit TTSSpeakFrame contexts have their own completion lifecycle.
        if context_id is not None:
            await super()._handle_aggregated_text(src_frame, context_id)
            return
        context_id = str(uuid4())
        self._segment_id = context_id
        self._segment_done.clear()
        self._segment_failed = False
        self._provider_finished = False
        try:
            await super()._handle_aggregated_text(src_frame, context_id)
            if self.audio_context_available(context_id):
                await self.flush_audio(context_id)
                await self._segment_done.wait()
                if not self._provider_finished:
                    # A timed-out request can still deliver audio on the old
                    # socket. Fence it before sending the next sentence.
                    await self._disconnect()
                    await self._connect()
        finally:
            self._segment_id = None

    async def append_to_audio_context(
        self, context_id: str | None, frame: Frame | WordTimestamp | None
    ):
        if (
            context_id
            and context_id == self._segment_id
            and self.audio_context_available(context_id)
        ):
            if isinstance(frame, ErrorFrame):
                self._segment_failed = True
            elif isinstance(frame, TTSStoppedFrame) and not self._segment_failed:
                self._provider_finished = True
                frame = SynthesisCompletedFrame(context_id=context_id)
        await super().append_to_audio_context(context_id, frame)

    async def push_error_frame(self, error: ErrorFrame, force_treat_as_permanent: bool = False):
        if self._segment_id is not None:
            self._segment_failed = True
        await super().push_error_frame(error, force_treat_as_permanent)

    async def _handle_interruption(self, frame: InterruptionFrame, direction: FrameDirection):
        # A sentence may have reached the WebSocket before its start frame
        # reached output. Force the existing SDK socket fence in that window.
        if self.get_audio_contexts():
            self._tts_started = True
        await super()._handle_interruption(frame, direction)

    async def on_audio_context_completed(self, context_id: str):
        if context_id == self._segment_id:
            self._segment_done.set()
        await super().on_audio_context_completed(context_id)


def rtp_boundary(connection: SmallWebRTCConnection) -> tuple[int, int, int] | None:
    """Return a conservative RTP boundary after a drained SmallWebRTC output queue.

    aiortc 1.18 exposes packet counts but not the RTP timestamp in its public
    sender stats. Its pinned sender tracks the last encoded packet timestamp.
    Allow two further 20 ms packets for the track's 10 ms chunks and Opus's
    buffered samples. The browser must observe this boundary on the same SSRC.
    Fail closed if the pinned sender implementation changes.
    """
    for sender in connection.pc.getSenders():
        if sender.track is None or sender.track.kind != "audio":
            continue
        timestamp = getattr(sender, "_RTCRtpSender__rtp_timestamp", None)
        rate = getattr(sender, "_RTCRtpSender__rtp_clock_rate", None)
        ssrc = getattr(sender, "_ssrc", None)
        if type(timestamp) is int and type(rate) is int and rate > 0 and type(ssrc) is int:
            return ssrc, timestamp, (timestamp + rate * 40 // 1000) % (2**32)
    return None
