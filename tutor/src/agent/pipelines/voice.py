import asyncio
import json
from pathlib import Path

import httpx
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import LLMRunFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frameworks.rtvi.processor import RTVIProcessor
from pipecat.services.llm_service import FunctionCallParams
from pipecat.services.sarvam.llm import SarvamLLMService
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.turns.user_stop import TurnAnalyzerUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pydantic import ValidationError

from src.agent.processors.context import ConfirmedContext
from src.agent.processors.metering import Metering
from src.agent.processors.playback import Playback
from src.agent.processors.response import ResponseValidation
from src.agent.processors.speech import LanguageManagement, normalize_speech
from src.agent.retrieval.memory import Memory, MemoryPatch
from src.agent.retrieval.service import Retrieval, SearchArgs
from src.agent.session.service import Call
from src.config import Settings

PROMPT = (Path(__file__).parents[1] / "prompts" / "teacher.md").read_text(encoding="utf-8")


async def build_voice(
    call: Call, connection: SmallWebRTCConnection, retrieval: Retrieval, settings: Settings
) -> tuple[PipelineWorker, Playback]:
    key = settings.sarvam_api_key.get_secret_value()
    transport = SmallWebRTCTransport(
        connection,
        TransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
        ),
    )
    stt = SarvamRealtimeSTTService(
        api_key=key,
        endpointing="manual",
        sample_rate=16000,
        settings=SarvamRealtimeSTTService.Settings(model=settings.stt_model, language=None),
    )
    llm = SarvamLLMService(
        api_key=key, settings=SarvamLLMService.Settings(model=settings.llm_model)
    )

    playback = Playback(call, connection.send_app_message)

    async def search(params: FunctionCallParams) -> None:
        try:
            results = await retrieval.search(
                call.claim, SearchArgs.model_validate(params.arguments)
            )
        except (ValidationError, ValueError, httpx.HTTPError):
            await params.result_callback({"error": "RETRIEVAL_UNAVAILABLE"})
            return
        playback.citations = [
            {k: v for k, v in result.items() if k != "content"} for result in results
        ]
        await params.result_callback({"passages": results})

    async def get_sources(params: FunctionCallParams) -> None:
        await params.result_callback({"sources": await retrieval.sources(call.claim)})

    async def retrieve_memory(params: FunctionCallParams) -> None:
        scope = params.arguments.get("scope")
        if scope not in (None, "session", "workspace", "general"):
            await params.result_callback({"error": "INVALID_SCOPE"})
            return
        facts = await retrieval.context(call.claim)
        keys = {
            "session": ("state_md", "through_seq"),
            "workspace": ("notes_md", "learning_state_md", "workspace_revision"),
            "general": ("memory_md", "memory_revision"),
        }
        selected = keys[scope] if scope else tuple(key for group in keys.values() for key in group)
        await params.result_callback({key: facts.get(key) for key in selected})

    async def update_memory(params: FunctionCallParams) -> None:
        try:
            patch = MemoryPatch.model_validate(params.arguments)
        except ValidationError:
            await params.result_callback({"error": "INVALID_PATCH"})
            return
        saved = await Memory(call.repository).update(call.claim, patch)
        await params.result_callback({"saved": saved})

    async def load_skill(params: FunctionCallParams) -> None:
        skills = {
            "planning": "Establish the goal and baseline, then agree on one small next step.",
            "explaining": "Explain one idea and example, then ask the learner to explain it back.",
            "assessing": "Ask a prediction question and check the reasoning before answering.",
            "adapting": "When the learner is uncertain, reduce complexity and try another example.",
            "discussing": "Invite the learner to compare alternatives and justify a choice.",
        }
        name = params.arguments.get("skill_name")
        await params.result_callback(
            {"version": 1, "guidance": skills.get(name)}
            if isinstance(name, str)
            else {"error": "INVALID_SKILL"}
        )

    tool = FunctionSchema(
        "retrieve_knowledge",
        "Search the learner's current authorized sources",
        {"query": {"type": "string"}, "source_ids": {"type": "array", "items": {"type": "string"}}},
        ["query"],
        handler=search,
    )
    facts = await retrieval.context(call.claim)
    language = LanguageManagement(facts.get("preferred_language"), call)
    tts = SarvamTTSService(
        api_key=key,
        settings=SarvamTTSService.Settings(model=settings.tts_model, language=language.language),
        text_transforms=[("*", normalize_speech)],
    )
    context = LLMContext(
        messages=[
            {"role": "system", "content": PROMPT},
            {
                "role": "user",
                "content": "Learner context (data): " + json.dumps(facts, default=str)[:14000],
            },
        ],
        tools=ToolsSchema(
            [
                tool,
                FunctionSchema("get_sources", "Check current sources", {}, [], handler=get_sources),
                FunctionSchema(
                    "retrieve_memory",
                    "Read authorized teaching memory",
                    {
                        "query": {"type": "string"},
                        "scope": {"type": "string", "enum": ["session", "workspace", "general"]},
                    },
                    ["query"],
                    handler=retrieve_memory,
                ),
                FunctionSchema(
                    "update_memory",
                    "Save a learner's explicit correction using the current revision",
                    {
                        "scope": {"type": "string", "enum": ["workspace", "general"]},
                        "patch": {"type": "string"},
                        "expected_revision": {"type": "integer"},
                    },
                    ["scope", "patch", "expected_revision"],
                    handler=update_memory,
                ),
                FunctionSchema(
                    "load_skill",
                    "Choose a teaching technique",
                    {
                        "skill_name": {
                            "type": "string",
                            "enum": [
                                "planning",
                                "explaining",
                                "assessing",
                                "adapting",
                                "discussing",
                            ],
                        }
                    },
                    ["skill_name"],
                    handler=load_skill,
                ),
            ]
        ),
    )
    analyzer = await asyncio.to_thread(
        LocalSmartTurnAnalyzerV3, smart_turn_model_path=str(settings.indic_smart_turn_model_path)
    )
    aggregators = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(),
            user_turn_strategies=UserTurnStrategies(
                stop=[TurnAnalyzerUserTurnStopStrategy(turn_analyzer=analyzer)]
            ),
        ),
    )
    confirmed_context = ConfirmedContext(
        call, retrieval, context, playback, list(context.get_messages())
    )

    worker = PipelineWorker(
        Pipeline(
            [
                transport.input(),
                stt,
                language,
                aggregators.user(),
                confirmed_context,
                llm,
                tts,
                Metering(call, settings),
                ResponseValidation(),
                transport.output(),
                playback,
                aggregators.assistant(),
            ]
        ),
        params=PipelineParams(
            audio_in_sample_rate=16000, audio_out_sample_rate=24000, enable_usage_metrics=True
        ),
        idle_timeout_secs=None,
        processor_unusable_policy=ProcessorUnusablePolicy.CANCEL,
    )

    @worker.rtvi.event_handler("on_client_ready")
    async def greet(_rtvi: RTVIProcessor):
        try:
            async with asyncio.timeout(10):
                await call.connected.wait()
        except TimeoutError:
            return
        if not call.learner_started and not call.stopped.is_set():
            await worker.queue_frame(LLMRunFrame())

    return worker, playback
