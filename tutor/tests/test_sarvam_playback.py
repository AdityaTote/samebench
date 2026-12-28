import asyncio
from collections.abc import AsyncGenerator

from pipecat.frames.frames import (
    Frame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TTSAudioRawFrame,
    TTSStoppedFrame,
    TTSTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.workers.runner import WorkerRunner

from src.agent.processors.sarvam_playback import ConfirmableSarvamTTS, SynthesisCompletedFrame
from src.agent.processors.speech import normalize_speech


class FixtureSarvam(ConfirmableSarvamTTS):
    """Exercise the real Pipecat text aggregation and audio-context sequencer."""

    def __init__(self):
        super().__init__(api_key="fixture", text_transforms=[("*", normalize_speech)])
        self.requests: list[tuple[str, str]] = []
        self.flushes: list[str] = []

    async def _connect(self):
        pass

    async def _disconnect(self):
        pass

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        self.requests.append((context_id, text))
        yield None

    async def flush_audio(self, context_id: str | None = None):
        assert context_id is not None
        self.flushes.append(context_id)
        await self.append_to_audio_context(
            context_id, TTSAudioRawFrame(bytes(960), 24000, 1, context_id=context_id)
        )
        await self.append_to_audio_context(context_id, TTSStoppedFrame(context_id=context_id))
        await self.remove_audio_context(context_id)


class Collector(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.frames: list[Frame] = []
        self.finished = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM:
            self.frames.append(frame)
            if isinstance(frame, LLMFullResponseEndFrame):
                self.finished.set()
        await self.push_frame(frame, direction)


async def test_sarvam_streamed_sentences_have_distinct_audio_boundaries():
    tts = FixtureSarvam()
    collector = Collector()
    worker = PipelineWorker(Pipeline([tts, collector]), idle_timeout_secs=None)
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    task = asyncio.create_task(runner.run(worker))
    try:
        await worker.queue_frames(
            [
                LLMFullResponseStartFrame(),
                LLMTextFrame("TTL means time to live. "),
                LLMTextFrame("यह एक example है।"),
                LLMFullResponseEndFrame(),
            ]
        )
        async with asyncio.timeout(10):
            await collector.finished.wait()
        texts = [frame for frame in collector.frames if isinstance(frame, TTSTextFrame)]
        completed = [
            frame for frame in collector.frames if isinstance(frame, SynthesisCompletedFrame)
        ]
        assert len(texts) == len(completed) == len(tts.flushes) == 2
        assert [frame.context_id for frame in texts] == tts.flushes
        assert [frame.context_id for frame in completed] == tts.flushes
        assert len(set(tts.flushes)) == 2
        assert texts[0].text.strip() == "TTL means time to live."
        assert "T T L" in tts.requests[0][1]
        assert texts[1].text.strip() == "यह एक example है।"
    finally:
        await worker.cancel()
        await task
