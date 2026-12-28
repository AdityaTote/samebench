from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pipecat.frames.frames import (
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.text.base_text_aggregator import TextType

from src.agent.processors.playback import Playback
from src.agent.processors.sarvam_playback import SynthesisCompletedFrame
from src.agent.session.repository import SessionRepository
from src.agent.session.schema import Claim
from src.agent.session.service import Call


@pytest.fixture
def playback(monkeypatch: pytest.MonkeyPatch):
    repository = object.__new__(SessionRepository)
    append = AsyncMock(side_effect=range(1, 100))
    monkeypatch.setattr(repository, "append_turn", append)
    monkeypatch.setattr(repository, "mark_interrupted", AsyncMock())
    monkeypatch.setattr(repository, "save_confirmed_agent", AsyncMock(return_value=1))
    claim = Claim(
        session_id=uuid4(),
        user_id=uuid4(),
        workspace_id=uuid4(),
        owner="test",
        generation=1,
        budget=100,
        duration=0,
    )
    messages = []
    peer = Playback(Call(repository, claim), messages.append, lambda: (42, 900, 1000))
    monkeypatch.setattr(peer, "push_frame", AsyncMock())
    return peer, repository, messages


async def frame(peer, value):
    await peer.process_frame(value, FrameDirection.DOWNSTREAM)


async def sentence(peer, text, *, completed=True, audio=True):
    context_id = str(uuid4())
    await frame(peer, TTSStartedFrame(context_id=context_id))
    spoken = TTSTextFrame(text, TextType.SENTENCE)
    spoken.context_id = context_id
    spoken.will_be_spoken = True
    await frame(peer, spoken)
    if audio:
        # SmallWebRTC rechunks speech and loses context_id on output audio.
        await frame(peer, TTSAudioRawFrame(b"\0" * 960, 24000, 1))
    stop = SynthesisCompletedFrame if completed else TTSStoppedFrame
    await frame(peer, stop(context_id=context_id))
    return spoken


async def test_normal_conversation_multilingual_streaming_and_ack_dedup(playback):
    peer, repository, messages = playback
    await peer.user_turn("Finance समझाओ please.")
    await frame(peer, LLMFullResponseStartFrame())
    peer.citations = [{"source_id": "fixture"}]
    spoken = await sentence(peer, "TTL means time to live.")
    assert not spoken.append_to_context
    await sentence(peer, "यह एक example है।")
    await frame(peer, LLMFullResponseEndFrame())
    assert [m["segment"] for m in messages] == [1, 2]
    assert repository.append_turn.await_count == 1
    response = peer.response_id
    await peer.progress("stale", 2, 42, 1000)
    await peer.progress(response, 3, 42, 1000)
    await peer.progress(response, 1, 43, 1000)
    await peer.progress(response, 1, 42, 999)
    assert repository.append_turn.await_count == 1
    await peer.progress(response, 2, 42, 1000)
    await peer.progress(response, 2, 42, 1000)
    await peer.user_turn("ठीक है")
    assert [call.args[1:3] for call in repository.append_turn.await_args_list] == [
        ("user", "Finance समझाओ please."),
        ("user", "ठीक है"),
    ]
    repository.save_confirmed_agent.assert_awaited_once()
    assert (
        repository.save_confirmed_agent.await_args.args[2]
        == "TTL means time to live. यह एक example है।"
    )
    assert repository.save_confirmed_agent.await_args.args[-1] == [{"source_id": "fixture"}]
    repository.mark_interrupted.assert_not_awaited()


async def test_interrupted_reply_retains_confirmed_prefix_and_rejects_late_ack(playback):
    peer, repository, messages = playback
    await frame(peer, LLMFullResponseStartFrame())
    await sentence(peer, "Finance involves revenue and expenses.")
    response = peer.response_id
    await peer.progress(response, 1, 42, 1000)
    await sentence(peer, "Assets and liabilities.")
    await frame(peer, InterruptionFrame())
    await peer.progress(response, 2, 42, 1000)
    await peer.user_turn("Wait, explain expenses.")
    assert messages[-1] == {"type": "playback.cancel", "response_id": response}
    assert [call.args[1:3] for call in repository.append_turn.await_args_list] == [
        ("user", "Wait, explain expenses."),
    ]
    repository.save_confirmed_agent.assert_awaited_once()
    assert (
        repository.save_confirmed_agent.await_args.args[2]
        == "Finance involves revenue and expenses."
    )
    repository.mark_interrupted.assert_awaited_once_with(peer.call.claim, 1)


async def test_greeting_cancelled_before_playback_and_failed_synthesis(playback):
    peer, repository, messages = playback
    await frame(peer, LLMFullResponseStartFrame())
    await sentence(peer, "Hello", audio=False)
    await sentence(peer, "Unfinished", completed=False)
    await frame(peer, InterruptionFrame())
    await peer.user_turn("Hello tutor")
    await frame(peer, LLMFullResponseStartFrame())
    await frame(peer, LLMTextFrame("Internal generated content"))
    await frame(peer, LLMFullResponseEndFrame())
    assert not messages
    assert repository.append_turn.await_count == 1


async def test_hangup_and_reconnect_fence_old_peer(playback):
    peer, repository, _ = playback
    await frame(peer, LLMFullResponseStartFrame())
    await sentence(peer, "First sentence.")
    response = peer.response_id
    peer.call.stop("user_hangup")
    # Acknowledgement already received can finish before the sealing lock.
    await peer.progress(response, 1, 42, 1000)
    await peer.settle()
    await peer.progress(response, 1, 42, 1000)
    assert repository.save_confirmed_agent.await_count == 1
    reconnect = Playback(Call(repository, peer.call.claim), lambda _: None, lambda: None)
    await reconnect.progress(response, 1, 42, 1000)
    assert repository.save_confirmed_agent.await_count == 1


async def test_failed_synthesis_does_not_bridge_a_gap_in_confirmed_reply(playback):
    peer, repository, messages = playback
    await frame(peer, LLMFullResponseStartFrame())
    await sentence(peer, "First sentence.")
    await peer.progress(peer.response_id, 1, 42, 1000)
    await sentence(peer, "Partly synthesized sentence.", completed=False)
    await sentence(peer, "Third sentence.")
    await frame(peer, LLMFullResponseEndFrame())
    await peer.settle()

    assert [item["segment"] for item in messages if item["type"] == "playback.segment"] == [1]
    assert repository.save_confirmed_agent.await_args.args[2] == "First sentence."
    repository.mark_interrupted.assert_awaited_once_with(peer.call.claim, 1)


async def test_seal_retries_received_acknowledgement_with_same_turn_id(playback):
    peer, repository, _ = playback
    repository.save_confirmed_agent.side_effect = [TimeoutError, 1]
    await frame(peer, LLMFullResponseStartFrame())
    await sentence(peer, "Finished before hangup.")
    await frame(peer, LLMFullResponseEndFrame())
    with pytest.raises(TimeoutError):
        await peer.progress(peer.response_id, 1, 42, 1000)

    peer.call.stop("user_hangup")
    await peer.settle()

    first, retry = repository.save_confirmed_agent.await_args_list
    assert first == retry
    repository.mark_interrupted.assert_not_awaited()


async def test_consecutive_exchanges_keep_turn_order_and_ignore_prior_response_progress(playback):
    peer, repository, _ = playback
    order: list[tuple[str, str]] = []

    def append_user(_claim, speaker, text, *_):
        order.append((speaker, text))
        return len(order)

    def save_agent(_claim, _id, text, *_):
        order.append(("agent", text))
        return len(order)

    repository.append_turn.side_effect = append_user
    repository.save_confirmed_agent.side_effect = save_agent

    prior_response = None
    for question, reply in [("First question?", "First answer."), ("Second?", "Second answer.")]:
        await peer.user_turn(question)
        await frame(peer, LLMFullResponseStartFrame())
        await sentence(peer, reply)
        await frame(peer, LLMFullResponseEndFrame())
        if prior_response is not None:
            await peer.progress(prior_response, 1, 42, 1000)
            assert order[-1] == ("user", question)
        await peer.progress(peer.response_id, 1, 42, 1000)
        prior_response = peer.response_id

    await peer.settle()
    assert order == [
        ("user", "First question?"),
        ("agent", "First answer."),
        ("user", "Second?"),
        ("agent", "Second answer."),
    ]
    repository.mark_interrupted.assert_not_awaited()
