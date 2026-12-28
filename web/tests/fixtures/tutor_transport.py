"""Local browser test only: real Tutor signaling, media, acknowledgement and storage."""

import asyncio
import math
import os
from array import array
from uuid import uuid4

import uvicorn
from pipecat.frames.frames import (
    InterruptionFrame,
    LLMFullResponseStartFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frameworks.rtvi.processor import RTVIProcessor
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.utils.text.base_text_aggregator import TextType
from src.agent import main
from src.agent.processors.playback import Playback
from src.agent.processors.sarvam_playback import SynthesisCompletedFrame, rtp_boundary
from src.agent.retrieval.service import Retrieval
from src.agent.session.service import Call
from src.api.main import create_app
from src.config import Settings


async def fixture_voice(
    call: Call,
    connection: SmallWebRTCConnection,
    retrieval: Retrieval,
    _settings: Settings,
) -> tuple[PipelineWorker, Playback]:
    transport = SmallWebRTCTransport(
        connection, TransportParams(audio_in_enabled=True, audio_out_enabled=True)
    )
    playback = Playback(call, connection.send_app_message, lambda: rtp_boundary(connection))
    worker = PipelineWorker(
        Pipeline([transport.input(), transport.output(), playback]),
        params=PipelineParams(audio_out_sample_rate=24000),
        idle_timeout_secs=None,
    )

    @worker.rtvi.event_handler("on_client_ready")
    async def media_fixture(_rtvi: RTVIProcessor) -> None:
        await call.connected.wait()
        facts = await retrieval.context(call.claim)
        text = "Reconnect fixture reply"
        if not facts.get("through_seq") and not await retrieval.history(call.claim):
            text = "Confirmed fixture turn 21"
            if os.getenv("SAMEBENCH_TEST_PHASE") == "4":
                sources = await retrieval.sources(call.claim)
                source = next(item for item in sources if item["is_searchable"])
                for i in range(20):
                    await playback.user_turn(f"Confirmed fixture turn {i + 1:02d}")
                playback.citations = [{
                    "source_id": source["source_id"],
                    "title": source["title"],
                    "version": source["active_version"],
                    "locations": [{"line_start": 1, "line_end": 2}],
                }]
        # Let Chromium receive the initial silent RTP packets before the speech.
        await asyncio.sleep(0.5)
        context_id = str(uuid4())
        spoken = TTSTextFrame(text, TextType.SENTENCE)
        spoken.context_id = context_id
        spoken.will_be_spoken = True
        audio = array("h", (int(1200 * math.sin(2 * math.pi * 440 * i / 24000)) for i in range(12000)))
        await worker.queue_frames([
            LLMFullResponseStartFrame(),
            TTSStartedFrame(context_id=context_id),
            spoken,
            TTSAudioRawFrame(audio.tobytes(), 24000, 1, context_id=context_id),
            SynthesisCompletedFrame(context_id=context_id),
        ])
        # The synthetic next sentence never plays. Wait for an actual browser
        # acknowledgement of the first before simulating the interruption.
        async with asyncio.timeout(10):
            while not playback.confirmed and not call.stopped.is_set():
                await asyncio.sleep(0.02)
        if not call.stopped.is_set():
            await worker.queue_frame(InterruptionFrame())

    return worker, playback


if __name__ == "__main__":
    main.build_voice = fixture_voice
    uvicorn.run(create_app(), host="127.0.0.1", port=58090, access_log=False)
