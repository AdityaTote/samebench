"""Sarvam LLM adapter enforcing centralized context budgets, max_tokens, and recovery."""

import asyncio
from typing import Any
from uuid import UUID

import structlog
from openai import APIError, APIStatusError, APITimeoutError, AsyncStream
from openai.types.chat import ChatCompletionChunk
from pipecat.adapters.llm.services.open_ai_adapter import OpenAILLMInvocationParams
from pipecat.frames.frames import Frame, LLMFullResponseEndFrame
from pipecat.metrics.metrics import LLMTokenUsage, TTFBMetricsData
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.sarvam.llm import SarvamLLMService

from src.agent.processors.speech import SessionLanguageState
from src.agent.prompts.budget import (
    ACTUAL_INPUT_TOKENS,
    CONTEXT_REDUCTIONS,
    ESTIMATION_ABS_ERROR,
    LLM_TTFT_SECONDS,
    OUTPUT_TOKENS,
    BudgetReport,
    ContextBudgetManager,
    ContextOverflowError,
    record_budget_metrics,
)

logger = structlog.get_logger(__name__)

_CONTEXT_LIMIT_MARKERS = (
    "context_length_exceeded",
    "context length",
    "maximum context",
    "too many tokens",
    "prompt is too long",
    "exceeds the maximum",
)
_FALLBACK_MESSAGES = {
    "english": "That was too large to process. Which part should we focus on?",
    "hinglish": "यह context बहुत बड़ा हो गया। किस part पर focus करें?",
    "hindi": "यह सामग्री बहुत लंबी है। हम किस हिस्से पर ध्यान दें?",
    "marathi": "हा मजकूर खूप मोठा आहे. आपण कोणत्या भागावर लक्ष देऊया?",
    "tamil": "இந்த உரை மிகவும் நீளமாக உள்ளது. எந்தப் பகுதியில் கவனம் செலுத்தலாம்?",
    "telugu": "ఈ సమాచారం చాలా పెద్దది. ఏ భాగంపై దృష్టి పెడదాం?",
    "bengali": "এই লেখাটি অনেক বড়। আমরা কোন অংশে মন দেব?",
    "gujarati": "આ લખાણ ઘણું લાંબું છે. આપણે કયા ભાગ પર ધ્યાન આપીએ?",
    "kannada": "ಈ ಪಠ್ಯ ತುಂಬಾ ಉದ್ದವಾಗಿದೆ. ಯಾವ ಭಾಗದ ಮೇಲೆ ಗಮನ ಹರಿಸೋಣ?",
    "malayalam": "ഈ ഉള്ളടക്കം വളരെ നീളമുള്ളതാണ്. നമുക്ക് ഏത് ഭാഗത്ത് ശ്രദ്ധിക്കാം?",
    "punjabi": "ਇਹ ਲਿਖਤ ਬਹੁਤ ਲੰਮੀ ਹੈ। ਅਸੀਂ ਕਿਸ ਹਿੱਸੇ ਉੱਤੇ ਧਿਆਨ ਦੇਈਏ?",
    "odia": "ଏହି ଲେଖା ବହୁତ ଲମ୍ବା। ଆମେ କେଉଁ ଅଂଶ ଉପରେ ଧ୍ୟାନ ଦେବା?",
}


def is_context_limit_error(exc: BaseException) -> bool:
    if isinstance(exc, APIStatusError) and exc.status_code == 413:
        return True
    if not isinstance(exc, APIError):
        return False
    text = f"{getattr(exc, 'code', '') or ''} {exc}".casefold()
    return any(marker in text for marker in _CONTEXT_LIMIT_MARKERS)


class BudgetedSarvamLLMService(SarvamLLMService):
    """Applies context budget compaction, dynamic language state, max_tokens, and error recovery."""

    def __init__(
        self,
        *,
        budget_manager: ContextBudgetManager,
        language_state: SessionLanguageState,
        session_id: UUID | None = None,
        **kwargs: Any,
    ):
        super().__init__(**kwargs)
        self.budget_manager = budget_manager
        self.language_state = language_state
        self.session_id = session_id
        self._last_report: BudgetReport | None = None
        self._output_started = False
        self._response_cancelled = False

    def build_chat_completion_params(self, params_from_context: OpenAILLMInvocationParams) -> dict:
        params = super().build_chat_completion_params(params_from_context)
        params["max_tokens"] = self.budget_manager.config.output_reservation
        return params

    async def get_chat_completions(self, context: LLMContext) -> AsyncStream[ChatCompletionChunk]:
        params_from_context = await self._invocation_params(context)
        raw_messages = [dict(m) for m in params_from_context.get("messages", [])]
        raw_tools = params_from_context.get("tools")

        budgeted = self.budget_manager.prepare(
            raw_messages,
            tools=raw_tools,
            active_style=self.language_state.style,
            language_switched=self.language_state.switched,
        )
        self._last_report = budgeted.report
        record_budget_metrics(budgeted.report)
        logger.info(
            "context_budget_applied",
            session_id=str(self.session_id) if self.session_id else None,
            estimator=budgeted.report.estimator_kind,
            estimated_input_tokens=budgeted.report.estimated_input_tokens,
            effective_input_limit=budgeted.report.effective_input_limit,
            utilization_ratio=budgeted.report.utilization_ratio,
            system_tokens=budgeted.report.system_tokens,
            tools_tokens=budgeted.report.tools_tokens,
            learner_context_tokens=budgeted.report.learner_context_tokens,
            history_tokens=budgeted.report.history_tokens,
            retrieval_tokens=budgeted.report.retrieval_tokens,
            skills_and_tools_tokens=budgeted.report.skills_and_tools_tokens,
            reductions=budgeted.report.reductions_applied,
            history_turns_dropped=budgeted.report.history_turns_dropped,
            tool_pairs_dropped=budgeted.report.tool_pairs_dropped,
            chunks_dropped=budgeted.report.chunks_dropped,
            active_language_injected=budgeted.report.active_language_injected,
        )

        params = self.build_chat_completion_params(
            {**params_from_context, "messages": budgeted.messages}  # type: ignore[typeddict-item]
        )
        try:
            return await self._create_stream(params)
        except Exception as exc:
            if not is_context_limit_error(exc):
                raise
            CONTEXT_REDUCTIONS.labels(reason="context_limit_retry").inc()
            retry_limit = max(1, int(budgeted.report.effective_input_limit * 0.65))
            retried = self.budget_manager.prepare(
                raw_messages,
                tools=raw_tools,
                active_style=self.language_state.style,
                language_switched=self.language_state.switched,
                budget_override=retry_limit,
                emergency_retry=True,
            )
            self._last_report = retried.report
            record_budget_metrics(retried.report)
            logger.warning(
                "context_limit_retry",
                session_id=str(self.session_id) if self.session_id else None,
                retry_limit=retry_limit,
                estimated_input_tokens=retried.report.estimated_input_tokens,
                reductions=retried.report.reductions_applied,
            )
            retry_params = self.build_chat_completion_params(
                {**params_from_context, "messages": retried.messages}  # type: ignore[typeddict-item]
            )
            try:
                return await self._create_stream(retry_params)
            except Exception as retry_exc:
                if is_context_limit_error(retry_exc):
                    raise ContextOverflowError(
                        "Provider rejected request after context budget retry"
                    ) from retry_exc
                raise

    async def _create_stream(self, params: dict[str, Any]) -> AsyncStream[ChatCompletionChunk]:
        if self._retry_on_timeout:
            try:
                return await asyncio.wait_for(
                    self._client.chat.completions.create(**params),
                    timeout=self._retry_timeout_secs,
                )
            except (TimeoutError, APITimeoutError):
                return await self._client.chat.completions.create(**params)
        return await self._client.chat.completions.create(**params)

    async def _process_context(self, context: LLMContext):
        self._output_started = False
        self._last_report = None
        try:
            await super()._process_context(context)
        except asyncio.CancelledError:
            self._response_cancelled = True
            raise
        except (ContextOverflowError, APIError) as exc:
            if not isinstance(exc, ContextOverflowError) and not is_context_limit_error(exc):
                raise
            CONTEXT_REDUCTIONS.labels(reason="context_limit_exhausted").inc()
            # Late SSE errors are never replayed. If text started streaming, let
            # the existing response close without appending a second answer.
            logger.warning(
                "context_limit_exhausted",
                session_id=str(self.session_id) if self.session_id else None,
                output_started=self._output_started,
            )
            if not self._output_started:
                style = self.language_state.style or "english"
                await self._push_llm_text(
                    _FALLBACK_MESSAGES.get(style, _FALLBACK_MESSAGES["english"])
                )
        finally:
            await self.cancel_ttfb_metrics()

    async def push_frame(self, frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM):
        if self._response_cancelled and isinstance(frame, LLMFullResponseEndFrame):
            # Pipecat emits a normal end frame in its finally block after
            # cancellation, before forwarding the interruption. TTS would
            # otherwise flush the interrupted response's buffered text.
            self._response_cancelled = False
            return
        await super().push_frame(frame, direction)

    async def _push_llm_text(self, text: str):
        self._output_started = True
        await super()._push_llm_text(text)

    async def stop_ttfb_metrics(self, *, end_time: float | None = None):
        if self.can_generate_metrics() and self.metrics_enabled:
            frame = await self._metrics.stop_ttfb_metrics(end_time=end_time)
            if frame:
                for metric in frame.data:
                    if isinstance(metric, TTFBMetricsData):
                        LLM_TTFT_SECONDS.observe(metric.value)
                await self.push_frame(frame)

    async def start_llm_usage_metrics(self, tokens: LLMTokenUsage):
        ACTUAL_INPUT_TOKENS.observe(tokens.prompt_tokens)
        OUTPUT_TOKENS.observe(tokens.completion_tokens)
        estimated = self._last_report.estimated_input_tokens if self._last_report else None
        estimation_error = (tokens.prompt_tokens - estimated) if estimated is not None else None
        if estimation_error is not None:
            ESTIMATION_ABS_ERROR.observe(abs(estimation_error))
        logger.info(
            "llm_token_usage_reconciled",
            session_id=str(self.session_id) if self.session_id else None,
            estimator=self._last_report.estimator_kind if self._last_report else None,
            estimated_input_tokens=estimated,
            actual_input_tokens=tokens.prompt_tokens,
            output_tokens=tokens.completion_tokens,
            estimation_error=estimation_error,
        )
        await super().start_llm_usage_metrics(tokens)
