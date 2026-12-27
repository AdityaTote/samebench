import structlog
from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InterruptionFrame,
    MetricsFrame,
    TTSAudioRawFrame,
    TTSStoppedFrame,
)
from pipecat.metrics.metrics import (
    LLMUsageMetricsData,
    STTUsageMetricsData,
    TTFBMetricsData,
    TTSUsageMetricsData,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from prometheus_client import Histogram

from src.agent.session.service import Call
from src.config import Settings

logger = structlog.get_logger(__name__)
LATENCY = Histogram("samebench_tutor_provider_ttfb_seconds", "Provider first output latency")


class Metering(FrameProcessor):
    def __init__(self, call: Call, settings: Settings):
        super().__init__()
        self.call = call
        self.settings = settings
        self.audio_seconds = 0.0

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM:
            if isinstance(frame, TTSAudioRawFrame):
                self.audio_seconds += len(frame.audio) / (
                    2 * frame.sample_rate * frame.num_channels
                )
            elif (
                isinstance(frame, (TTSStoppedFrame, InterruptionFrame, EndFrame, CancelFrame))
                and self.audio_seconds
            ):
                await self.call.repository.meter(
                    self.call.claim,
                    f"tutor:{self.call.claim.owner}:audio:{frame.id}",
                    "tts_audio",
                    self.settings.tts_model,
                    self.audio_seconds,
                    "seconds",
                )
                self.audio_seconds = 0.0
        if isinstance(frame, MetricsFrame) and direction == FrameDirection.DOWNSTREAM:
            for index, metric in enumerate(frame.data):
                key = f"tutor:{self.call.claim.owner}:{frame.id}:{index}"
                if isinstance(metric, LLMUsageMetricsData):
                    for kind, quantity in (
                        ("llm_input", metric.value.prompt_tokens),
                        ("llm_output", metric.value.completion_tokens),
                    ):
                        await self.call.repository.meter(
                            self.call.claim,
                            f"{key}:{kind}",
                            kind,
                            self.settings.llm_model,
                            quantity,
                            "tokens",
                        )
                elif isinstance(metric, TTSUsageMetricsData):
                    await self.call.repository.meter(
                        self.call.claim,
                        key,
                        "tts_text",
                        self.settings.tts_model,
                        metric.value,
                        "characters",
                    )
                elif isinstance(metric, STTUsageMetricsData):
                    await self.call.repository.meter(
                        self.call.claim,
                        key,
                        "stt_audio",
                        self.settings.stt_model,
                        metric.value.audio_seconds,
                        "seconds",
                    )
                elif isinstance(metric, TTFBMetricsData):
                    LATENCY.observe(metric.value)
                    logger.info(
                        "provider_ttfb",
                        session_id=str(self.call.claim.session_id),
                        processor=metric.processor,
                        model=metric.model,
                        ttfb_ms=round(metric.value * 1000, 1),
                    )
        await self.push_frame(frame, direction)
