"""Local browser test only: run Tutor signaling, Pipecat media and call storage."""

import os

import uvicorn
from pipecat.frames.frames import OutputAudioRawFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frameworks.rtvi.processor import RTVIProcessor
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from src.agent import main
from src.agent.processors.playback import Playback
from src.agent.retrieval.service import Retrieval
from src.agent.session.service import Call
from src.api.main import create_app
from src.config import Settings


async def fixture_voice(
    call: Call,
    connection: SmallWebRTCConnection,
    _retrieval: Retrieval,
    _settings: Settings,
) -> tuple[PipelineWorker, Playback]:
    transport = SmallWebRTCTransport(
        connection, TransportParams(audio_in_enabled=True, audio_out_enabled=True)
    )
    worker = PipelineWorker(
        Pipeline([transport.input(), transport.output()]), idle_timeout_secs=None
    )

    @worker.rtvi.event_handler("on_client_ready")
    async def media_fixture(_rtvi: RTVIProcessor) -> None:
        await call.connected.wait()
        if os.getenv("SAMEBENCH_TEST_PHASE") == "4":
            sources = await _retrieval.sources(call.claim)
            source = next(item for item in sources if item["is_searchable"])
            for i in range(21):
                await call.repository.append_turn(
                    call.claim,
                    "agent" if i == 20 else "user",
                    f"Confirmed fixture turn {i + 1:02d}",
                    i * 40,
                    (i + 1) * 40,
                    interrupted=i == 20,
                    citations=[
                        {
                            "source_id": source["source_id"],
                            "title": source["title"],
                            "version": source["active_version"],
                            "locations": [{"line_start": 1, "line_end": 2}],
                        }
                    ]
                    if i == 20
                    else None,
                )
        connection.send_app_message(
            {
                "type": "playback.segment",
                "response_id": "fixture",
                "segment": 1,
                "text": "Unconfirmed fixture phrase",
            }
        )
        await worker.queue_frame(OutputAudioRawFrame(bytes(16_000), 16_000, 1))

    return worker, Playback(call, connection.send_app_message)


if __name__ == "__main__":
    main.build_voice = fixture_voice
    uvicorn.run(create_app(), host="127.0.0.1", port=58090, access_log=False)
