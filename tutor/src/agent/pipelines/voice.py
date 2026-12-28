import asyncio
import time

import httpx
import structlog
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import LLMRunFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMAssistantAggregator,
    LLMUserAggregatorParams,
)
from pipecat.processors.frameworks.rtvi.processor import RTVIProcessor
from pipecat.services.llm_service import FunctionCallParams
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.turns.user_stop import TurnAnalyzerUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pydantic import ValidationError

from src.agent.processors.context import ConfirmedUserAggregator
from src.agent.processors.metering import Metering
from src.agent.processors.playback import Playback
from src.agent.processors.response import ResponseValidation
from src.agent.processors.sarvam_playback import ConfirmableSarvamTTS, rtp_boundary
from src.agent.processors.speech import (
    LanguageManagement,
    SessionLanguageState,
    normalize_speech,
    resolve_tts_pace,
)
from src.agent.prompts.budget import (
    TOOL_EXECUTION_SECONDS,
    ContextBudgetConfig,
    ContextBudgetManager,
)
from src.agent.prompts.builder import SKILLS, SYSTEM_PROMPT, learner_context, skill_result
from src.agent.providers.sarvam_llm import BudgetedSarvamLLMService
from src.agent.retrieval.memory import Memory, MemoryPatch
from src.agent.retrieval.service import Retrieval, SearchArgs
from src.agent.session.service import Call
from src.config import Settings

logger = structlog.get_logger(__name__)
_VAD_STOP_SECS = 0.5
_STT_FINALIZATION_BUDGET_SECS = 1.0
_STT_STREAM_TYPE = "balanced"
_STT_MODE = "codemix"


async def load_skill(params: FunctionCallParams) -> None:
    await params.result_callback(skill_result(params.arguments.get("skill_name")))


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
    facts = await retrieval.context(call.claim)
    restored_style = (
        await retrieval.session_language(call.claim) if call.claim.reconnecting else None
    )
    language_state = SessionLanguageState()
    language = LanguageManagement(
        facts.get("preferred_language"), call, state=language_state, restored_style=restored_style
    )
    tts_pace = resolve_tts_pace(facts.get("preferences"), settings.tts_pace)
    budget_manager = ContextBudgetManager(
        ContextBudgetConfig(
            model_context_limit=settings.llm_context_limit,
            system_and_tools_target=settings.llm_system_and_tools_target,
            learner_context_target=settings.llm_learner_context_target,
            history_target=settings.llm_history_target,
            retrieval_target=settings.llm_retrieval_target,
            skills_and_tools_target=settings.llm_skills_and_tools_target,
            output_reservation=settings.llm_max_tokens,
            safety_margin=settings.llm_safety_margin,
            tokenizer_path=settings.llm_tokenizer_path,
        )
    )
    ttfs_p99 = round(_VAD_STOP_SECS + _STT_FINALIZATION_BUDGET_SECS, 2)
    stt = SarvamRealtimeSTTService(
        api_key=key,
        endpointing="manual",
        sample_rate=16000,
        ttfs_p99_latency=ttfs_p99,
        settings=SarvamRealtimeSTTService.Settings(
            model=settings.stt_model,
            # Default to auto-detect + codemix unless restoring a single-language switch.
            language=language.stt_language,
            mode=_STT_MODE,
            stream_type=_STT_STREAM_TYPE,
        ),
    )
    llm = BudgetedSarvamLLMService(
        api_key=key,
        budget_manager=budget_manager,
        language_state=language_state,
        session_id=call.claim.session_id,
        settings=BudgetedSarvamLLMService.Settings(model=settings.llm_model),
    )

    def timed_tool(name: str, handler):
        async def wrapped(params: FunctionCallParams) -> None:
            started = time.monotonic()
            status = "ok"
            try:
                await handler(params)
            except Exception:
                status = "error"
                raise
            finally:
                elapsed = time.monotonic() - started
                TOOL_EXECUTION_SECONDS.labels(tool=name).observe(elapsed)
                logger.info(
                    "tool_executed",
                    session_id=str(call.claim.session_id),
                    tool=name,
                    status=status,
                    duration_ms=round(elapsed * 1000, 1),
                )

        return wrapped

    async def search(params: FunctionCallParams) -> None:
        started = time.monotonic()
        try:
            results = await retrieval.search(
                call.claim, SearchArgs.model_validate(params.arguments)
            )
        except (ValidationError, ValueError, httpx.HTTPError) as exc:
            logger.warning(
                "retrieve_knowledge_completed",
                session_id=str(call.claim.session_id),
                status="error",
                error_type=type(exc).__name__,
                duration_ms=round((time.monotonic() - started) * 1000, 1),
            )
            await params.result_callback({"error": "RETRIEVAL_UNAVAILABLE"})
            return
        logger.info(
            "retrieve_knowledge_completed",
            session_id=str(call.claim.session_id),
            status="ok",
            result_count=len(results),
            duration_ms=round((time.monotonic() - started) * 1000, 1),
        )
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

    tool = FunctionSchema(
        "retrieve_knowledge",
        "Search the learner's current authorized sources",
        {"query": {"type": "string"}, "source_ids": {"type": "array", "items": {"type": "string"}}},
        ["query"],
        handler=timed_tool("retrieve_knowledge", search),
    )
    tts = ConfirmableSarvamTTS(
        api_key=key,
        settings=ConfirmableSarvamTTS.Settings(
            model=settings.tts_model,
            voice=settings.tts_voice,
            pace=tts_pace,
            language=language.language,
        ),
        text_transforms=[("*", normalize_speech)],
    )
    playback = Playback(call, connection.send_app_message, lambda: rtp_boundary(connection))
    logger.info(
        "voice_pipeline_configured",
        session_id=str(call.claim.session_id),
        stt_model=settings.stt_model,
        stt_language=str(language.stt_language) if language.stt_language else "auto",
        stt_mode=_STT_MODE,
        stt_stream_type=_STT_STREAM_TYPE,
        llm_model=settings.llm_model,
        tts_model=settings.tts_model,
        tts_voice=settings.tts_voice,
        tts_pace=tts_pace,
        language=str(language.language) if language.language else "auto",
        vad_stop_secs=_VAD_STOP_SECS,
        ttfs_p99_latency=ttfs_p99,
    )
    context = LLMContext(
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": learner_context(facts),
            },
        ],
        tools=ToolsSchema(
            [
                tool,
                FunctionSchema(
                    "get_sources",
                    "Check current sources",
                    {},
                    [],
                    handler=timed_tool("get_sources", get_sources),
                ),
                FunctionSchema(
                    "retrieve_memory",
                    "Read authorized session, workspace, or general memory",
                    {
                        "query": {"type": "string"},
                        "scope": {"type": "string", "enum": ["session", "workspace", "general"]},
                    },
                    ["query"],
                    handler=timed_tool("retrieve_memory", retrieve_memory),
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
                    handler=timed_tool("update_memory", update_memory),
                ),
                FunctionSchema(
                    "load_skill",
                    (
                        "Load one conversational capability when specialized guidance "
                        "would improve the current response."
                    ),
                    {
                        "skill_name": {
                            "type": "string",
                            "enum": list(SKILLS),
                        }
                    },
                    ["skill_name"],
                    handler=timed_tool("load_skill", load_skill),
                ),
            ]
        ),
    )
    analyzer = await asyncio.to_thread(
        LocalSmartTurnAnalyzerV3, smart_turn_model_path=str(settings.indic_smart_turn_model_path)
    )
    user_aggregator = ConfirmedUserAggregator(
        call,
        retrieval,
        context,
        playback,
        params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=_VAD_STOP_SECS)),
            user_turn_strategies=UserTurnStrategies(
                stop=[TurnAnalyzerUserTurnStopStrategy(turn_analyzer=analyzer)],
            ),
        ),
    )

    @user_aggregator.event_handler("on_user_turn_started")
    async def on_user_turn_started(_aggregator: object, strategy: object) -> None:
        logger.info(
            "user_turn_started",
            session_id=str(call.claim.session_id),
            strategy=type(strategy).__name__,
        )

    @user_aggregator.event_handler("on_user_turn_stopped")
    async def on_user_turn_stopped(_aggregator: object, strategy: object, _message: object) -> None:
        logger.info(
            "user_turn_stopped",
            session_id=str(call.claim.session_id),
            strategy=type(strategy).__name__,
        )

    await user_aggregator.restore_history()
    assistant_aggregator = LLMAssistantAggregator(context)

    worker = PipelineWorker(
        Pipeline(
            [
                transport.input(),
                stt,
                language,
                user_aggregator,
                llm,
                tts,
                ResponseValidation(),
                Metering(call, settings),
                transport.output(),
                playback,
                assistant_aggregator,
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
        if not call.claim.reconnecting and not call.learner_started and not call.stopped.is_set():
            await worker.queue_frame(LLMRunFrame())

    return worker, playback
