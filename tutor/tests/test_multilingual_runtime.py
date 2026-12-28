"""Regression tests for multilingual language switching, memory guards, and v3 runtime alignment."""

import ast
from pathlib import Path
from uuid import uuid4

import pytest
from pipecat.frames.frames import (
    STTUpdateSettingsFrame,
    TranscriptionFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.transcriptions.language import Language

from src.agent.processors.speech import (
    LanguageManagement,
    detect_language_switch,
    resolve_provider_languages,
)
from src.agent.prompts.builder import SKILLS, SYSTEM_PROMPT, learner_context
from src.agent.retrieval.memory import is_explicit_persistent_memory_request
from src.agent.session.repository import SessionRepository
from src.agent.session.schema import Claim
from src.agent.session.service import Call

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"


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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Explain in Hindi.", "hindi"),
        ("Hindi mein samjhao.", "hindi"),
        ("Hinglish mein batao.", "hinglish"),
        ("English mein continue karo.", "english"),
        ("Thoda Hindi aur English mix karke samjhao.", "hinglish"),
        ("Ab English mein baat karte hain.", "english"),
        ("Explain this in Hinglish.", "hinglish"),
        ("Switch to Marathi.", "marathi"),
        ("हिंदी में समझाओ।", "hindi"),
        ("हिंग्लिश में बताओ।", "hinglish"),
        ("इंग्लिश में बात करते हैं।", "english"),
        ("हिंदी और इंग्लिश मिक्स करके समझाओ।", "hinglish"),
        ("Aaj ke liye Hindi mein samjhao.", "hindi"),
    ],
)
def test_explicit_multilingual_language_switching(text: str, expected: str) -> None:
    assert detect_language_switch(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "What is TTL?",
        "TTL kya hota hai?",
        "Cache expiry ka concept explain karo.",
        "API latency high kyun hoti hai?",
        "I studied Hindi in school.",
        "This PDF is written in English.",
        "I know both Hindi and English.",
        "Don't switch to Hindi.",
        "Hindi mein mat samjhao.",
        "हिंदी में मत बोलो।",
    ],
)
def test_technical_terms_mentions_and_negations_do_not_switch_language(text: str) -> None:
    assert detect_language_switch(text) is None


async def test_hinglish_separates_conversational_style_from_provider_language() -> None:
    processor = LanguageManagement("en-IN", _make_call())
    assert processor.conversation_style == "english"
    assert processor.language == Language.EN_IN
    assert processor.stt_language is None

    pushed: list[tuple[object, FrameDirection]] = []

    async def capture(frame: object, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        pushed.append((frame, direction))

    processor.push_frame = capture  # type: ignore[method-assign]

    # Switch to Hindi -> pins both STT and TTS to HI_IN.
    hi_frame = TranscriptionFrame(
        "Hindi mein samjhao.", "user", "2026-12-29T00:00:00Z", Language.EN_IN, finalized=True
    )
    await processor.process_frame(hi_frame, FrameDirection.DOWNSTREAM)
    assert processor.conversation_style == "hindi"
    assert processor.language == Language.HI_IN
    assert processor.stt_language == Language.HI_IN
    assert len(pushed) == 3
    assert isinstance(pushed[0][0], STTUpdateSettingsFrame)
    assert pushed[0][0].delta is not None
    assert pushed[0][0].delta.language == Language.HI_IN
    assert isinstance(pushed[1][0], TTSUpdateSettingsFrame)
    assert pushed[1][0].delta is not None
    assert pushed[1][0].delta.language == Language.HI_IN

    # Switch to Hinglish -> STT returns to auto-detect codemix (None), TTS stays HI_IN.
    pushed.clear()
    hinglish_frame = TranscriptionFrame(
        "Hinglish mein batao.", "user", "2026-12-29T00:00:05Z", Language.HI_IN, finalized=True
    )
    await processor.process_frame(hinglish_frame, FrameDirection.DOWNSTREAM)
    assert processor.conversation_style == "hinglish"
    assert processor.language == Language.HI_IN
    assert processor.stt_language is None
    assert len(pushed) == 2
    assert isinstance(pushed[0][0], STTUpdateSettingsFrame)
    assert pushed[0][0].delta is not None
    assert pushed[0][0].delta.language is None
    assert pushed[1] == (hinglish_frame, FrameDirection.DOWNSTREAM)

    # Isolated technical term in codemix does not alter style or provider language.
    pushed.clear()
    term_frame = TranscriptionFrame(
        "TTL ka exact role kya hota hai?",
        "user",
        "2026-12-29T00:00:10Z",
        Language.EN_IN,
        finalized=True,
    )
    await processor.process_frame(term_frame, FrameDirection.DOWNSTREAM)
    assert processor.conversation_style == "hinglish"
    assert processor.language == Language.HI_IN
    assert processor.stt_language is None
    assert pushed == [(term_frame, FrameDirection.DOWNSTREAM)]

    # Switch back to English -> pins both STT and TTS to EN_IN.
    pushed.clear()
    en_frame = TranscriptionFrame(
        "Ab English mein baat karte hain.",
        "user",
        "2026-12-29T00:00:15Z",
        Language.HI_IN,
        finalized=True,
    )
    await processor.process_frame(en_frame, FrameDirection.DOWNSTREAM)
    assert processor.conversation_style == "english"
    assert processor.language == Language.EN_IN
    assert processor.stt_language == Language.EN_IN
    assert isinstance(pushed[0][0], STTUpdateSettingsFrame)
    assert pushed[0][0].delta is not None
    assert pushed[0][0].delta.language == Language.EN_IN
    assert isinstance(pushed[1][0], TTSUpdateSettingsFrame)
    assert pushed[1][0].delta is not None
    assert pushed[1][0].delta.language == Language.EN_IN


def test_preferred_hinglish_initializes_provider_languages_without_forcing_stt() -> None:
    processor = LanguageManagement("hinglish", _make_call())
    assert processor.conversation_style == "hinglish"
    assert processor.language == Language.HI_IN
    assert processor.stt_language is None
    assert resolve_provider_languages("hinglish") == (None, Language.HI_IN)
    assert resolve_provider_languages("hindi") == (Language.HI_IN, Language.HI_IN)


@pytest.mark.parametrize(
    ("latest", "patch"),
    [
        ("Remember that I already know Python.", "I already know Python"),
        ("Ye yaad rakhna.", "Ye yaad rakhna"),
        ("Isko yaad rakhna.", "Isko yaad rakhna"),
        ("Aage se mujhe examples ke saath samjhana.", "examples ke saath samjhana"),
        ("Remember my preference for short explanations.", "short explanations"),
        ("Hamesha concise jawab dena.", "concise jawab dena"),
        ("इसे याद रखना कि मुझे Python आती है।", "मुझे Python आती है"),
        ("आगे से मुझे उदाहरण के साथ समझाना।", "उदाहरण के साथ समझाना"),
        ("Note kar lo ki main beginner hoon.", "main beginner hoon"),
    ],
)
def test_explicit_multilingual_memory_requests_are_allowed(latest: str, patch: str) -> None:
    assert is_explicit_persistent_memory_request(latest, patch) is True


@pytest.mark.parametrize(
    ("latest", "patch"),
    [
        # Negations
        ("Don't remember this.", "this"),
        ("Do not save my pace preference.", "my pace preference"),
        ("Isko yaad mat rakhna.", "Isko"),
        ("Ye yaad nahi rakhna.", "Ye"),
        ("इसे याद मत रखना।", "इसे"),
        ("Forget that I mentioned Redis.", "Redis"),
        # Temporary / session-only preferences
        ("Just for this session, use bullet points.", "bullet points"),
        ("Just for this session, remember to be brief.", "be brief"),
        ("Aaj ke liye Hindi mein samjhao.", "Hindi mein samjhao"),
        ("Sirf is call ke liye slow bolo.", "slow bolo"),
        ("आज के लिए हिंदी में समझाओ।", "हिंदी में समझाओ"),
        ("सिर्फ इस सेशन के लिए याद रखना।", "याद रखना"),
        # Ordinary conversation without persistence request
        ("I already know Python.", "I already know Python"),
        ("Can you give me an example?", "example"),
        # Fabricated patch not spoken by user
        ("Remember that I prefer short answers.", "I prefer long lectures"),
        ("", "anything"),
    ],
)
def test_negated_temporary_and_implicit_memory_requests_are_rejected(
    latest: str, patch: str
) -> None:
    assert is_explicit_persistent_memory_request(latest, patch) is False


def test_no_legacy_skill_names_or_stale_tool_descriptions_in_runtime_source() -> None:
    voice_source = (SRC_ROOT / "agent" / "pipelines" / "voice.py").read_text(encoding="utf-8")
    tree = ast.parse(voice_source)
    tool_descriptions: dict[str, str] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "FunctionSchema"
            and len(node.args) >= 2
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[1], ast.Constant)
        ):
            tool_descriptions[str(node.args[0].value)] = str(node.args[1].value)

    assert "teaching technique" not in voice_source
    assert "nontrivial lesson decision" not in voice_source
    assert "Read authorized teaching memory" not in voice_source
    assert tool_descriptions["load_skill"] == (
        "Load one conversational capability when specialized guidance "
        "would improve the current response."
    )
    assert tool_descriptions["retrieve_memory"] == (
        "Read authorized session, workspace, or general memory"
    )

    for path in (SRC_ROOT / "agent" / "prompts").rglob("*.md"):
        content = path.read_text(encoding="utf-8")
        assert "planning —" not in content
        assert "assessing —" not in content
        assert "adapting —" not in content

    assert tuple(SKILLS) == ("exploring", "explaining", "discussing", "teaching", "practising")


def test_direct_question_continuity_keeps_base_prompt_clean_and_skips_skills() -> None:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": learner_context({"title": "Caching", "preferred_language": "hinglish"}),
        },
        {"role": "user", "content": "What is TTL?"},
        {
            "role": "assistant",
            "content": "TTL matlab time to live—cache mein data kitni der valid rahega.",
        },
        {"role": "user", "content": "I already know this part."},
    ]
    assert "never delay a direct answer to run a skill" in SYSTEM_PROMPT.casefold()
    assert all(guidance not in str(messages) for guidance in SKILLS.values())
    assert "hinglish" in str(messages[1])
