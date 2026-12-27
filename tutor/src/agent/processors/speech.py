import re

from pipecat.frames.frames import (
    Frame,
    TranscriptionFrame,
    TTSUpdateSettingsFrame,
    VADUserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transcriptions.language import Language
from pipecat.utils.text.base_text_aggregator import TextType

from src.agent.session.service import Call

LANGUAGES = {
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
REQUEST = re.compile(
    r"\b(?:explain|speak|reply|answer|teach|continue) in (" + "|".join(LANGUAGES) + r")\b", re.I
)
ACRONYM = re.compile(r"\b[A-Z]{2,6}\b")
CITATION = re.compile(r"\[(?:source|chunk|citation)[:\s][^\]]+\]", re.I)


async def normalize_speech(text: str, _text_type: str | TextType) -> str:
    return ACRONYM.sub(lambda match: " ".join(match.group()), CITATION.sub("", text))


class LanguageManagement(FrameProcessor):
    def __init__(self, preferred: object, call: Call):
        super().__init__()
        self.call = call
        self.language = LANGUAGES.get(preferred.casefold()) if isinstance(preferred, str) else None
        if self.language is None and isinstance(preferred, str):
            self.language = next(
                (lang for lang in LANGUAGES.values() if lang.value == preferred), None
            )

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, (VADUserStartedSpeakingFrame, TranscriptionFrame)):
            self.call.learner_started = True
        if (
            isinstance(frame, TranscriptionFrame)
            and frame.finalized
            and direction == FrameDirection.DOWNSTREAM
        ):
            match = REQUEST.search(frame.text)
            selected = LANGUAGES[match.group(1).lower()] if match else self.language
            if (
                selected is None
                and len(frame.text.split()) >= 3
                and frame.language in LANGUAGES.values()
            ):
                selected = frame.language
            if selected is not None and selected != self.language:
                self.language = selected
                await self.push_frame(
                    TTSUpdateSettingsFrame(delta=SarvamTTSService.Settings(language=selected)),
                    direction,
                )
        await self.push_frame(frame, direction)
