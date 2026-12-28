import json
import re
from dataclasses import dataclass

import structlog
from pipecat.frames.frames import (
    Frame,
    STTUpdateSettingsFrame,
    TranscriptionFrame,
    TTSUpdateSettingsFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transcriptions.language import Language
from pipecat.utils.text.base_text_aggregator import TextType

from src.agent.session.service import Call

logger = structlog.get_logger(__name__)

_PACE_OFFSETS = {
    "slow": -0.15,
    "normal": 0.0,
    "fast": 0.15,
}


def resolve_tts_pace(preferences: object, base_pace: float) -> float:
    """Map learner pace preference onto Sarvam's [0.5, 2.0] TTS pace range."""
    data = preferences
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            data = None
    pace = data.get("pace") if isinstance(data, dict) else None
    offset = _PACE_OFFSETS.get(pace.casefold(), 0.0) if isinstance(pace, str) else 0.0
    return max(0.5, min(2.0, round(base_pace + offset, 2)))


# Provider BCP-47 languages supported by Sarvam TTS/STT.
# Hinglish is a conversational style without its own provider code:
# it pairs HI_IN TTS normalization with auto-detect codemix STT (language=None).
LANGUAGES: dict[str, Language] = {
    "english": Language.EN_IN,
    "hindi": Language.HI_IN,
    "marathi": Language.MR_IN,
    "tamil": Language.TA_IN,
    "telugu": Language.TE_IN,
    "bengali": Language.BN_IN,
    "gujarati": Language.GU_IN,
    "kannada": Language.KN_IN,
    "malayalam": Language.ML_IN,
    "punjabi": Language.PA_IN,
    "odia": Language.OR_IN,
}

_STYLE_ALIASES: dict[str, str] = {
    **{name: name for name in LANGUAGES},
    "hinglish": "hinglish",
    "angrezi": "english",
    "हिंदी": "hindi",
    "हिन्दी": "hindi",
    "इंग्लिश": "english",
    "अंग्रेजी": "english",
    "अंग्रेज़ी": "english",
    "हिंग्लिश": "hinglish",
    "मराठी": "marathi",
    "तमिल": "tamil",
    "तेलुगु": "telugu",
    "बंगाली": "bengali",
    "गुजराती": "gujarati",
    "कन्नड़": "kannada",
    "मलयालम": "malayalam",
    "पंजाबी": "punjabi",
    "ओडिया": "odia",
    "उड़िया": "odia",
}
_ALIAS_PATTERN = "|".join(
    sorted((re.escape(alias) for alias in _STYLE_ALIASES), key=len, reverse=True)
)

_NEGATED_SWITCH = re.compile(
    r"(?:\b(?:don['\u2019]?t|do\s+not|never|stop)\s+(?:\w+\s+){0,2}"
    r"(?:switch|speak|reply|answer|explain|talk|continue)\b"
    r"|\b(?:mat|nahi|nahin)\s+(?:switch|bolo|bolna|samjhao|batao)\b"
    r"|\b(?:mein|me|main)\s+(?:mat|nahi|nahin)\b"
    r"|में\s+(?:मत|नहीं)\b)",
    re.I,
)

_MIXED_HINGLISH = re.compile(
    r"(?:(?:hindi|हिंदी|हिन्दी)\s*(?:aur|and|और|/|-|\+)\s*(?:english|इंग्लिश|अंग्रेजी|अंग्रेज़ी)"
    r"|(?:english|इंग्लिश|अंग्रेजी|अंग्रेज़ी)\s*(?:aur|and|और|/|-|\+)\s*(?:hindi|हिंदी|हिन्दी))"
    r"(?:[^.?!]{0,40}(?:\bmix\b|\bexplain\b|\bspeak\b|\breply\b|\banswer\b|\bsamjhao\b|\bbatao\b"
    r"|\bbolo\b|\bbaat\b|मिक्स|समझाओ|समझाइए|बताओ|बताइए|बोलो|बात))?",
    re.I,
)
_MIXED_REQUIREMENT = re.compile(
    r"\b(?:mix|explain|speak|reply|answer|talk|chat|continue|switch|samjhao|samjha|batao|bata"
    r"|bolo|baat)\b|मिक्स|समझाओ|समझाइए|बताओ|बताइए|बोलो|बात",
    re.I,
)

_SWITCH_PATTERNS = (
    re.compile(
        r"\b(?:explain|speak|reply|answer|teach|continue|talk|switch|respond|chat|discuss)"
        r"(?:\s+(?:this|it|that|to\s+me))?\s+(?:in|to)\s+(?P<lang>"
        + _ALIAS_PATTERN
        + r")(?=$|[\s.,!?;:])",
        re.I,
    ),
    re.compile(
        r"(?:^|[\s.,!?;:])(?P<lang>" + _ALIAS_PATTERN + r")\s+(?:mein|me|main)\s+"
        r"(?:hi\s+)?(?:samjhao|samjha|samjhana|batao|bata|bolo|bolna|baat\s+karte|baat\s+karo"
        r"|baat\s+karein|continue|explain|reply|answer|jawab|likho|karo|rakho|switch)(?=$|[\s.,!?;:])",
        re.I,
    ),
    re.compile(
        r"\bab\s+(?P<lang>" + _ALIAS_PATTERN + r")\s+(?:mein|me|main)\b",
        re.I,
    ),
    re.compile(
        r"(?P<lang>" + _ALIAS_PATTERN + r")\s+में\s+"
        r"(?:ही\s+)?(?:समझाओ|समझाइए|बताओ|बताइए|बोलो|बोलिए|बात\s+करते|बात\s+करो|बात\s+करें"
        r"|जवाब|कंटिन्यू|लिखो|करो)",
        re.I,
    ),
)

ACRONYM = re.compile(r"\b[A-Z]{2,6}\b")
CITATION = re.compile(r"\[(?:source|chunk|citation)[:\s][^\]]+\]", re.I)


def detect_language_switch(text: str) -> str | None:
    """Return a canonical conversational style on an explicit switch request, else None."""
    cleaned = text.strip()
    if not cleaned or _NEGATED_SWITCH.search(cleaned):
        return None
    if _MIXED_HINGLISH.search(cleaned) and _MIXED_REQUIREMENT.search(cleaned):
        return "hinglish"
    for pattern in _SWITCH_PATTERNS:
        match = pattern.search(cleaned)
        if match:
            alias = match.group("lang").casefold()
            return _STYLE_ALIASES.get(alias)
    return None


def resolve_provider_languages(style: str) -> tuple[Language | None, Language | None]:
    """Map conversational style to (stt_language, tts_language) for Sarvam providers.

    Hinglish keeps STT in auto-detect codemix mode (None) while giving TTS HI_IN.
    """
    if style == "hinglish":
        return None, Language.HI_IN
    provider_lang = LANGUAGES.get(style)
    return provider_lang, provider_lang


async def normalize_speech(text: str, _text_type: str | TextType) -> str:
    return ACRONYM.sub(lambda match: " ".join(match.group()), CITATION.sub("", text))


@dataclass
class SessionLanguageState:
    """In-memory per-call language preference shared with the LLM adapter (never persisted)."""

    style: str | None = None
    provider_language: Language | None = None
    switched: bool = False


class LanguageManagement(FrameProcessor):
    def __init__(
        self,
        preferred: object,
        call: Call,
        state: SessionLanguageState | None = None,
        *,
        restored_style: str | None = None,
    ):
        super().__init__()
        self.call = call
        self.state = state if state is not None else SessionLanguageState()
        self.conversation_style: str | None = None
        self.language: Language | None = None
        # Voice pipeline constructs STT with language=None + mode="codemix" so mixed
        # speech is auto-detected until an explicit single-language switch arrives.
        self.stt_language: Language | None = None

        if restored_style is not None:
            self.conversation_style = restored_style
            self.stt_language, self.language = resolve_provider_languages(restored_style)
            self.state.switched = True
        elif isinstance(preferred, str):
            key = preferred.strip().casefold()
            if key in _STYLE_ALIASES:
                self.conversation_style = _STYLE_ALIASES[key]
                _, self.language = resolve_provider_languages(self.conversation_style)
            else:
                matched = next(
                    ((name, lang) for name, lang in LANGUAGES.items() if lang.value == preferred),
                    None,
                )
                if matched is not None:
                    self.conversation_style, self.language = matched
        self.state.style = self.conversation_style
        self.state.provider_language = self.language

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, (VADUserStartedSpeakingFrame, TranscriptionFrame)):
            self.call.learner_started = True
        if direction == FrameDirection.DOWNSTREAM:
            if isinstance(frame, VADUserStartedSpeakingFrame):
                logger.info(
                    "vad_user_started_speaking",
                    session_id=str(self.call.claim.session_id),
                )
            elif isinstance(frame, VADUserStoppedSpeakingFrame):
                logger.info(
                    "vad_user_stopped_speaking",
                    session_id=str(self.call.claim.session_id),
                    stop_secs=frame.stop_secs,
                )
        if (
            isinstance(frame, TranscriptionFrame)
            and frame.finalized
            and direction == FrameDirection.DOWNSTREAM
        ):
            requested_style = detect_language_switch(frame.text)
            if requested_style is not None:
                self.conversation_style = requested_style
                self.state.style = requested_style
                self.state.switched = True
                next_stt, next_tts = resolve_provider_languages(requested_style)
                self.state.provider_language = next_tts
                if next_stt != self.stt_language:
                    self.stt_language = next_stt
                    await self.push_frame(
                        STTUpdateSettingsFrame(
                            delta=SarvamRealtimeSTTService.Settings(language=next_stt)
                        ),
                        FrameDirection.UPSTREAM,
                    )
                if next_tts is not None and next_tts != self.language:
                    self.language = next_tts
                    await self.push_frame(
                        TTSUpdateSettingsFrame(delta=SarvamTTSService.Settings(language=next_tts)),
                        direction,
                    )
            elif (
                self.language is None
                and len(frame.text.split()) >= 3
                and frame.language in LANGUAGES.values()
            ):
                self.language = frame.language
                self.stt_language = frame.language
                self.conversation_style = next(
                    (name for name, lang in LANGUAGES.items() if lang == frame.language),
                    self.conversation_style,
                )
                self.state.style = self.conversation_style
                self.state.provider_language = frame.language
                await self.push_frame(
                    STTUpdateSettingsFrame(
                        delta=SarvamRealtimeSTTService.Settings(language=frame.language)
                    ),
                    FrameDirection.UPSTREAM,
                )
                await self.push_frame(
                    TTSUpdateSettingsFrame(
                        delta=SarvamTTSService.Settings(language=frame.language)
                    ),
                    direction,
                )
        await self.push_frame(frame, direction)
