from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMFullResponseStartFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor


class ResponseValidation(FrameProcessor):
    """Fence synthesis contexts invalidated by a barge-in before transport output."""

    def __init__(self):
        super().__init__()
        self.active_contexts: set[str] = set()
        self.invalidated: set[str] = set()
        self.accepting = False

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM:
            if isinstance(frame, InterruptionFrame):
                self.invalidated.update(self.active_contexts)
                self.active_contexts.clear()
                self.accepting = False
            elif isinstance(frame, LLMFullResponseStartFrame):
                # A tool continuation has its own LLM start, but earlier
                # sentence contexts still belong to this learner turn.
                self.accepting = True
            elif isinstance(
                frame, (TTSAudioRawFrame, TTSTextFrame, TTSStartedFrame, TTSStoppedFrame)
            ):
                context_id = frame.context_id
                if not self.accepting or context_id in self.invalidated:
                    return
                if context_id:
                    self.active_contexts.add(context_id)
        await self.push_frame(frame, direction)
