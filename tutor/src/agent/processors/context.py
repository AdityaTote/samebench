import asyncio

from pipecat.frames.frames import Frame, LLMContextUserTurnFrame
from pipecat.processors.aggregators.llm_context import LLMContext, LLMContextMessage
from pipecat.processors.aggregators.llm_response_universal import (
    LLMUserAggregator,
    LLMUserAggregatorParams,
)

from src.agent.processors.playback import Playback
from src.agent.retrieval.service import Retrieval
from src.agent.session.service import Call


class ConfirmedUserAggregator(LLMUserAggregator):
    """Persist the SDK's committed user turn before emitting its inference frame."""

    def __init__(
        self,
        call: Call,
        retrieval: Retrieval,
        context: LLMContext,
        playback: Playback,
        params: LLMUserAggregatorParams | None = None,
    ):
        super().__init__(context, params=params)
        self.call = call
        self.retrieval = retrieval
        self.playback = playback
        self.base = list(context.get_messages())

    async def restore_history(self) -> None:
        history = await self.retrieval.history(self.call.claim)
        turns: list[LLMContextMessage] = [
            {"role": "user", "content": turn["content"]}
            if turn["role"] == "user"
            else {"role": "assistant", "content": turn["content"]}
            for turn in history
        ]
        self.context.set_messages([*self.base, *turns])

    async def broadcast_frame(self, frame_cls: type[Frame], **kwargs):
        # Pipecat broadcasts this once when the user aggregator commits speech,
        # also during its CancelFrame final-aggregation path. Persist here so
        # cancellation cannot discard a queued downstream turn notification.
        if frame_cls is LLMContextUserTurnFrame and not kwargs.get("speculation", False):
            text = kwargs.get("text", "")
            if isinstance(text, str) and text.strip():
                write = asyncio.create_task(self.playback.user_turn(text))
                try:
                    await asyncio.shield(write)
                except asyncio.CancelledError:
                    await write
                    raise
                if not self.call.stopped.is_set():
                    await self.restore_history()
        await super().broadcast_frame(frame_cls, **kwargs)

    async def _run_llm(self):
        if not self.call.stopped.is_set():
            await super()._run_llm()
