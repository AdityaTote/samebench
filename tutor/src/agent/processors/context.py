from pipecat.frames.frames import Frame, LLMContextUserTurnFrame
from pipecat.processors.aggregators.llm_context import LLMContext, LLMContextMessage
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from src.agent.processors.playback import Playback
from src.agent.retrieval.service import Retrieval
from src.agent.session.service import Call

_MAX_HISTORY_TURNS = 40


def _conversational_turns(messages: list[LLMContextMessage]) -> list[LLMContextMessage]:
    """Keep spoken user/assistant text turns while dropping prior tool calls and outputs."""
    turns: list[LLMContextMessage] = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        content = message.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        text = content.strip()
        if not text:
            continue
        if role == "user":
            turns.append({"role": "user", "content": text})
        else:
            turns.append({"role": "assistant", "content": text})
    return turns[-_MAX_HISTORY_TURNS:]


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
        self._seeded = False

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
            # Seed from PostgreSQL on the first turn when resuming a call with prior history.
            # On fresh calls (greeting already in memory, no prior DB turns) and all subsequent
            # turns, keep live spoken assistant replies so missing/late playback acknowledgements
            # cannot erase what the tutor already said, while dropping prior tool calls/outputs.
            live = _conversational_turns(list(self.context.get_messages())[len(self.base) :])
            if not self._seeded:
                history = await self.retrieval.history(self.call.claim)
                self._seeded = True
                if len(history) > 1 or not live:
                    turns: list[LLMContextMessage] = []
                    for turn in history:
                        if turn["role"] == "user":
                            turns.append({"role": "user", "content": turn["content"]})
                        else:
                            turns.append({"role": "assistant", "content": turn["content"]})
                else:
                    turns = live
            else:
                turns = live
            current = frame.text.strip()
            if not turns or turns[-1] != {"role": "user", "content": current}:
                turns = [*turns, {"role": "user", "content": current}][-_MAX_HISTORY_TURNS:]
            self.context.set_messages([*self.base, *turns])
        await self.push_frame(frame, direction)
