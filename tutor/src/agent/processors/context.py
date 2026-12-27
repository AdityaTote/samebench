from pipecat.frames.frames import Frame, LLMContextUserTurnFrame
from pipecat.processors.aggregators.llm_context import LLMContext, LLMContextMessage
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from src.agent.processors.playback import Playback
from src.agent.retrieval.service import Retrieval
from src.agent.session.service import Call


class ConfirmedContext(FrameProcessor):
    def __init__(
        self,
        call: Call,
        retrieval: Retrieval,
        context: LLMContext,
        playback: Playback,
        base: list[LLMContextMessage],
    ):
        super().__init__()
        self.call = call
        self.retrieval = retrieval
        self.context = context
        self.playback = playback
        self.base = base

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if (
            isinstance(frame, LLMContextUserTurnFrame)
            and direction == FrameDirection.DOWNSTREAM
            and frame.text.strip()
            and not self.call.stopped.is_set()
        ):
            offset = self.call.duration() * 1000
            await self.call.repository.append_turn(
                self.call.claim, "user", frame.text, offset, offset
            )
            self.playback.citations = []
            history = await self.retrieval.history(self.call.claim)
            messages = list(self.base)
            for turn in history:
                if turn["role"] == "user":
                    messages.append({"role": "user", "content": turn["content"]})
                else:
                    messages.append({"role": "assistant", "content": turn["content"]})
            self.context.set_messages(messages)
        await self.push_frame(frame, direction)
