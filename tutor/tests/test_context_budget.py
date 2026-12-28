"""Regression tests for centralized context budgeting, dynamic language, and Sarvam adapter."""

import asyncio
import copy
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from openai import BadRequestError
from pipecat.frames.frames import (
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
)
from pipecat.metrics.metrics import LLMTokenUsage
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.sarvam.llm import SarvamLLMService
from pipecat.transcriptions.language import Language
from pydantic import ValidationError

from src.agent.processors.speech import LanguageManagement, SessionLanguageState
from src.agent.prompts.budget import (
    ContextBudgetConfig,
    ContextBudgetManager,
    ContextOverflowError,
    TokenEstimator,
)
from src.agent.prompts.builder import SYSTEM_PROMPT, learner_context
from src.agent.providers.sarvam_llm import BudgetedSarvamLLMService, is_context_limit_error
from src.agent.session.repository import SessionRepository
from src.agent.session.schema import Claim
from src.agent.session.service import Call
from src.config import Settings


def _make_call() -> Call:
    claim = Claim(
        session_id=uuid4(),
        user_id=uuid4(),
        workspace_id=uuid4(),
        owner="test",
        generation=1,
        budget=100,
        duration=0,
    )
    return Call(object.__new__(SessionRepository), claim)


def _bad_request(message: str, code: str = "context_length_exceeded") -> BadRequestError:
    err = BadRequestError.__new__(BadRequestError)
    err.message = message
    err.status_code = 400
    err.code = code
    err.body = {"error": {"message": message, "code": code}}
    err.args = (message,)
    return err


def _chunk(
    index: int, content: str, source_id: str = "src-1", version: int = 1
) -> dict[str, object]:
    return {
        "chunk_id": f"chunk-{index}",
        "source_id": source_id,
        "version": version,
        "title": "Cache basics.pdf",
        "content": content,
        "locations": [{"page": index + 1}],
    }


def _tool_pair(call_id: str, name: str, payload: dict[str, object]) -> list[dict[str, object]]:
    return [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": "{}"},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": call_id,
            "content": json.dumps(payload, ensure_ascii=False),
        },
    ]


def test_default_budget_allocations_sum_to_32k_and_validate_bounds() -> None:
    cfg = ContextBudgetConfig()
    assert (
        cfg.system_and_tools_target
        + cfg.learner_context_target
        + cfg.history_target
        + cfg.retrieval_target
        + cfg.skills_and_tools_target
        + cfg.output_reservation
        + cfg.safety_margin
        == cfg.model_context_limit
        == 32_000
    )
    assert cfg.effective_input_limit == 26_500
    assert cfg.output_reservation == 2_048
    assert TokenEstimator(cfg).estimator_kind == "utf8_byte_estimate"

    with pytest.raises(ValueError, match="does not exist"):
        TokenEstimator(ContextBudgetConfig(tokenizer_path="/nonexistent/tokenizer.json"))

    with pytest.raises(ValidationError):
        ContextBudgetConfig(
            model_context_limit=4_000, output_reservation=2_048, safety_margin=2_000
        )


def test_hindi_devanagari_estimates_more_conservatively_than_ascii_english() -> None:
    estimator = TokenEstimator(ContextBudgetConfig())
    english = "Cache expiry controls how long stored data stays valid before refetching. " * 20
    hindi = "कैश एक्सपायरी तय करती है कि स्टोर किया डेटा दोबारा लाने से पहले कितनी देर वैध रहेगा। " * 20
    assert estimator.estimate_text(hindi) > estimator.estimate_text(english)


def test_long_english_conversation_drops_oldest_turns_and_preserves_inputs() -> None:
    cfg = ContextBudgetConfig(
        model_context_limit=6_000,
        output_reservation=1_000,
        safety_margin=500,
        history_target=1_200,
    )
    manager = ContextBudgetManager(cfg)
    messages: list[dict[str, object]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": learner_context({"title": "Caching", "preferred_language": "en-IN"}),
        },
    ]
    for i in range(40):
        messages.append({"role": "user", "content": f"Turn {i}: " + ("cache detail " * 30)})
        messages.append({"role": "assistant", "content": f"Reply {i}: " + ("explanation " * 30)})
    latest = "Latest question: What happens on cache miss?"
    messages.append({"role": "user", "content": latest})

    snapshot = copy.deepcopy(messages)
    budgeted = manager.prepare(messages)

    assert messages == snapshot  # Never mutates caller's confirmed history.
    assert budgeted.report.estimated_input_tokens <= cfg.effective_input_limit
    assert budgeted.report.history_turns_dropped > 0
    assert budgeted.messages[0]["role"] == "system"
    assert budgeted.messages[-1] == {"role": "user", "content": latest}
    # Recent turns survive while oldest turns are dropped.
    joined = json.dumps(budgeted.messages)
    assert "Turn 0:" not in joined
    assert "Turn 39:" in joined


def test_long_hindi_and_hinglish_conversation_respects_budget_and_keeps_latest_turn() -> None:
    cfg = ContextBudgetConfig(
        model_context_limit=6_500,
        output_reservation=1_000,
        safety_margin=500,
        history_target=1_200,
    )
    manager = ContextBudgetManager(cfg)
    messages: list[dict[str, object]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": learner_context({"title": "Caching", "preferred_language": "hi-IN"}),
        },
    ]
    for i in range(18):
        messages.append(
            {"role": "user", "content": f"सवाल {i}: कैश एक्सपायरी और TTL कैसे काम करता है? " * 8}
        )
        messages.append(
            {
                "role": "assistant",
                "content": f"जवाब {i}: Cache mein data ek fixed time tak valid rehta hai. " * 8,
            }
        )
    latest = "Ab Hinglish mein batao, stale read kaise bachte hain?"
    messages.append({"role": "user", "content": latest})

    budgeted = manager.prepare(messages, active_style="hinglish", language_switched=True)

    assert budgeted.report.estimated_input_tokens <= cfg.effective_input_limit
    assert budgeted.report.history_turns_dropped > 0
    assert budgeted.report.active_language_injected is True
    assert budgeted.messages[-1]["content"] == latest
    assert "Active session language: Hinglish" in str(budgeted.messages[0]["content"])
    parsed_lc = json.loads(str(budgeted.messages[1]["content"]).split(": ", 1)[1])
    assert parsed_lc["active_conversation_language"] == "hinglish"


def test_oversized_retrieved_documents_preserve_source_provenance() -> None:
    cfg = ContextBudgetConfig(
        model_context_limit=10_000,
        output_reservation=1_000,
        safety_margin=500,
        retrieval_target=1_000,
    )
    manager = ContextBudgetManager(cfg)
    messages: list[dict[str, object]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": learner_context({"title": "Caching"})},
        {"role": "user", "content": "Explain TTL from my notes."},
        *_tool_pair(
            "call-ret",
            "retrieve_knowledge",
            {
                "passages": [
                    _chunk(0, "Primary fact about TTL expiry. " * 250),
                    _chunk(1, "Secondary detail about LRU eviction. " * 200),
                    _chunk(2, "Tertiary detail about write-back. " * 200),
                ]
            },
        ),
    ]

    budgeted = manager.prepare(messages)
    assert budgeted.report.estimated_input_tokens <= cfg.effective_input_limit
    assert budgeted.report.chunks_dropped >= 1 or budgeted.report.chunks_truncated >= 1
    tool_msg = next(m for m in budgeted.messages if m.get("role") == "tool")
    parsed = json.loads(str(tool_msg["content"]))
    assert len(parsed["passages"]) >= 1
    top = parsed["passages"][0]
    assert top["chunk_id"] == "chunk-0"
    assert top["source_id"] == "src-1"
    assert top["version"] == 1
    assert top["title"] == "Cache basics.pdf"
    assert top["locations"] == [{"page": 1}]


def test_large_memory_payloads_deduplicate_and_trim_lower_priority_fields() -> None:
    cfg = ContextBudgetConfig(
        model_context_limit=6_000,
        output_reservation=1_000,
        safety_margin=500,
        learner_context_target=800,
    )
    manager = ContextBudgetManager(cfg)
    shared_notes = "User likes concrete caching examples. " * 200
    messages: list[dict[str, object]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": learner_context(
                {
                    "initial_instruction": "Discuss invalidation",
                    "preferred_language": "en-IN",
                    "notes_md": shared_notes,
                    "memory_md": "Older cross-topic memory. " * 200,
                }
            ),
        },
        {"role": "user", "content": "What did I save about this workspace?"},
        *_tool_pair(
            "call-mem", "retrieve_memory", {"notes_md": shared_notes, "workspace_revision": 3}
        ),
    ]

    budgeted = manager.prepare(messages)
    assert budgeted.report.estimated_input_tokens <= cfg.effective_input_limit
    assert budgeted.report.redundant_memory_deduped == 1
    assert budgeted.report.learner_context_trimmed is True

    lc_payload = json.loads(str(budgeted.messages[1]["content"]).split(": ", 1)[1])
    assert lc_payload["initial_instruction"] == "Discuss invalidation"
    assert lc_payload["truncated"] is True

    mem_tool = next(m for m in budgeted.messages if m.get("role") == "tool")
    assert json.loads(str(mem_tool["content"]))["notes_md"] == "[already in learner context]"


def test_repeated_tool_calls_dedupe_chunks_and_keep_pairs_atomic() -> None:
    cfg = ContextBudgetConfig(
        model_context_limit=12_000,
        output_reservation=1_000,
        safety_margin=500,
    )
    manager = ContextBudgetManager(cfg)
    messages: list[dict[str, object]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": learner_context({"title": "Caching"})},
        {"role": "user", "content": "First lookup"},
        *_tool_pair(
            "call-1", "retrieve_knowledge", {"passages": [_chunk(0, "Repeated chunk text.")]}
        ),
        {"role": "assistant", "content": "Earlier reply."},
        {"role": "user", "content": "Second lookup"},
        *_tool_pair(
            "call-2", "retrieve_knowledge", {"passages": [_chunk(0, "Repeated chunk text.")]}
        ),
    ]

    budgeted = manager.prepare(messages)
    assert budgeted.report.chunks_dropped == 1
    # Verify no orphaned tool messages or dangling tool_call ids.
    emitted_call_ids: set[str] = set()
    for msg in budgeted.messages:
        tool_calls = msg.get("tool_calls")
        if msg.get("role") == "assistant" and isinstance(tool_calls, list):
            for call in tool_calls:
                emitted_call_ids.add(str(call["id"]))
        elif msg.get("role") == "tool":
            assert str(msg.get("tool_call_id")) in emitted_call_ids


def test_oversized_current_request_keeps_all_instructions_or_fails() -> None:
    manager = ContextBudgetManager()
    messages: list[dict[str, object]] = [
        {"role": "system", "content": "Fixture system prompt."},
        {"role": "user", "content": "important detail " * 200 + "Do not modify the source."},
    ]
    snapshot = copy.deepcopy(messages)
    with pytest.raises(ContextOverflowError):
        manager.prepare(messages, budget_override=250)
    assert messages == snapshot
    assert manager.prepare(messages).messages == snapshot


def test_retry_preserves_current_memory_result_and_rejects_dangling_calls() -> None:
    manager = ContextBudgetManager()
    memory_pair = _tool_pair("save", "update_memory", {"saved": True})
    lookup_pair = _tool_pair("read", "retrieve_memory", {"notes_md": "Memory. " * 300})
    messages = [
        {"role": "system", "content": "Fixture system prompt."},
        {"role": "user", "content": "Remember this."},
        *memory_pair,
        *lookup_pair,
    ]
    budgeted = manager.prepare(messages, budget_override=300, emergency_retry=True)
    assert budgeted.messages[2:4] == memory_pair
    assert budgeted.messages[4] == lookup_pair[0]
    assert budgeted.messages[5]["tool_call_id"] == "read"
    with pytest.raises(ContextOverflowError, match="incomplete"):
        manager.prepare(messages[:-1])


async def test_mid_call_language_switch_propagates_across_compaction_and_tools() -> None:
    state = SessionLanguageState()
    lang_proc = LanguageManagement("en-IN", _make_call(), state=state)
    lang_proc.push_frame = AsyncMock()  # type: ignore[method-assign]

    await lang_proc.process_frame(
        TranscriptionFrame(
            "Hinglish mein batao.", "user", "2026-12-29T00:00:00Z", Language.EN_IN, finalized=True
        ),
        FrameDirection.DOWNSTREAM,
    )
    assert state.style == "hinglish"
    assert state.switched is True

    captured_params: list[dict[str, object]] = []

    async def fake_create(**kwargs: object) -> object:
        captured_params.append(dict(kwargs))
        return object()

    manager = ContextBudgetManager(ContextBudgetConfig(model_context_limit=12_000))
    llm = BudgetedSarvamLLMService(
        api_key="fixture",
        budget_manager=manager,
        language_state=state,
        session_id=uuid4(),
        settings=BudgetedSarvamLLMService.Settings(model="sarvam-105b-conversations"),
    )
    llm._client = Mock()
    llm._client.chat.completions.create = AsyncMock(side_effect=fake_create)

    # Simulate context with stale preferred_language="en-IN" + post-tool inference turn.
    context = LLMContext(
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": learner_context({"preferred_language": "en-IN", "title": "Caching"}),
            },
            {"role": "user", "content": "TTL kya hota hai?"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "retrieve_knowledge", "arguments": '{"query":"TTL"}'},
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": "c1",
                "content": json.dumps({"passages": [_chunk(0, "TTL controls expiry.")]}),
            },
        ]
    )
    await llm.get_chat_completions(context)

    assert len(captured_params) == 1
    sent = captured_params[0]
    assert sent["max_tokens"] == 2_048
    sent_messages = sent["messages"]
    assert isinstance(sent_messages, list)
    assert "Active session language: Hinglish" in str(sent_messages[0]["content"])
    lc_payload = json.loads(str(sent_messages[1]["content"]).split(": ", 1)[1])
    assert lc_payload["active_conversation_language"] == "hinglish"
    assert lc_payload["preferred_language"] == "en-IN"  # Original pref untouched.
    # Underlying LLMContext itself was never mutated.
    assert "Active session language" not in str(context.get_messages()[0])


async def test_context_limit_error_retries_tighter_then_falls_back_gracefully() -> None:
    state = SessionLanguageState(style="english")
    manager = ContextBudgetManager(ContextBudgetConfig(model_context_limit=12_000))
    llm = BudgetedSarvamLLMService(
        api_key="fixture",
        budget_manager=manager,
        language_state=state,
        session_id=uuid4(),
        settings=BudgetedSarvamLLMService.Settings(model="sarvam-105b-conversations"),
    )
    llm._client = Mock()
    assert is_context_limit_error(_bad_request("maximum context length exceeded")) is True

    # Case 1: first call hits context overflow, retry succeeds.
    ok_stream = object()
    llm._client.chat.completions.create = AsyncMock(
        side_effect=[_bad_request("maximum context length exceeded"), ok_stream]
    )
    context = LLMContext(
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": learner_context({"title": "Caching"})},
            {"role": "user", "content": "Summarize"},
        ]
    )
    result = await llm.get_chat_completions(context)
    assert result is ok_stream
    assert llm._client.chat.completions.create.await_count == 2
    assert llm._last_report is not None and llm._last_report.emergency_retry is True

    # Usage reconciliation computes estimation error without raising.
    llm.push_frame = AsyncMock()  # type: ignore[method-assign]
    await llm.start_llm_usage_metrics(
        LLMTokenUsage(prompt_tokens=2_500, completion_tokens=42, total_tokens=2_542)
    )

    # Case 2: both attempts hit context overflow -> one localized response
    # through the SDK's normal framing, with no secondary response envelope.
    state.style = "hinglish"
    llm._client.chat.completions.create = AsyncMock(
        side_effect=[
            _bad_request("maximum context length exceeded"),
            _bad_request("maximum context length exceeded"),
        ]
    )
    pushed: list[object] = []

    async def capture(
        frame: object, _direction: FrameDirection = FrameDirection.DOWNSTREAM
    ) -> None:
        pushed.append(frame)

    llm.push_frame = capture  # type: ignore[method-assign]
    await llm.process_frame(LLMContextFrame(context), FrameDirection.DOWNSTREAM)
    assert [type(frame) for frame in pushed] == [
        LLMFullResponseStartFrame,
        LLMTextFrame,
        LLMFullResponseEndFrame,
    ]
    assert isinstance(pushed[1], LLMTextFrame)
    assert "किस part" in pushed[1].text
    assert llm._client.chat.completions.create.await_count == 2


async def test_cancelling_context_limit_retry_does_not_flush_a_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = BudgetedSarvamLLMService(
        api_key="fixture",
        budget_manager=ContextBudgetManager(),
        language_state=SessionLanguageState(style="hinglish"),
    )
    retry_started = asyncio.Event()
    calls = 0

    async def create_stream(_params: object):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise _bad_request("maximum context length exceeded")
        retry_started.set()
        await asyncio.Future()

    push = AsyncMock()
    monkeypatch.setattr(llm, "_create_stream", create_stream)
    monkeypatch.setattr(SarvamLLMService, "push_frame", push)
    context = LLMContext(messages=[{"role": "user", "content": "Explain expiry."}])
    task = asyncio.create_task(
        llm.process_frame(LLMContextFrame(context), FrameDirection.DOWNSTREAM)
    )
    async with asyncio.timeout(5):
        await retry_started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls == 2
    assert [type(call.args[0]) for call in push.await_args_list] == [LLMFullResponseStartFrame]


def test_settings_load_budget_defaults_and_validate_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = tmp_path / "model.onnx"
    model.touch()
    monkeypatch.setenv("DATABASE_URL", "postgresql://fixture")
    monkeypatch.setenv("VOICE_TOKEN_PUBLIC_KEY_B64", "fixture")
    monkeypatch.setenv("WORKER_PROBE_TOKEN", "probe")
    monkeypatch.setenv("WORKER_METRICS_TOKEN", "metrics")
    monkeypatch.setenv("SARVAM_API_KEY", "fixture")
    monkeypatch.setenv("INDIC_SMART_TURN_MODEL_PATH", str(model))

    settings = Settings()  # pyright: ignore[reportCallIssue]
    assert settings.llm_context_limit == 32_000
    assert settings.llm_max_tokens == 2_048
    assert settings.llm_history_target == 8_000
    assert settings.llm_retrieval_target == 8_000
    assert settings.llm_safety_margin == 3_452

    monkeypatch.setenv("LLM_MAX_TOKENS", "31000")
    with pytest.raises(ValidationError, match="llm_max_tokens"):
        Settings()  # pyright: ignore[reportCallIssue]
