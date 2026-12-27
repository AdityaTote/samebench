"""Root LLM service wrapping the single lifespan-owned provider client."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from src.config import Settings
from src.core.llm import LLMClientProtocol, extract_json_object
from src.worker.error import TransientTaskError

ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class TokenUsageRecord:
    """Measured provider token consumption for one LLM request."""

    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    call_index: int


class LLMService:
    """Reusable structured-output service taking prompt, content, and Pydantic target model."""

    def __init__(self, *, client: LLMClientProtocol, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_content: str,
        response_model: type[ModelT],
        model: str,
        temperature: float,
        reasoning_effort: str | None,
        call_index: int,
        schema_error_label: str,
        max_tokens: int | None = None,
    ) -> tuple[ModelT, TokenUsageRecord]:
        result = await self._client.complete_json(
            system_prompt=system_prompt,
            user_content=user_content,
            model=model,
            temperature=temperature,
            reasoning_effort=reasoning_effort,
            max_tokens=max_tokens or self._settings.llm_max_output_tokens,
        )
        data = extract_json_object(result.content)
        try:
            parsed = response_model.model_validate(data)
        except ValidationError as exc:
            raise TransientTaskError(
                "LLM_SCHEMA_INVALID",
                f"{schema_error_label} failed schema validation ({exc.error_count()} errors)",
            ) from exc
        usage = TokenUsageRecord(
            provider=result.provider,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            call_index=call_index,
        )
        return parsed, usage

    async def synthesize_report(
        self,
        *,
        system_prompt: str,
        user_content: str,
        response_model: type[ModelT],
        call_index: int,
    ) -> tuple[ModelT, TokenUsageRecord]:
        return await self.generate_json(
            system_prompt=system_prompt,
            user_content=user_content,
            response_model=response_model,
            model=self._settings.llm_synthesis_model,
            temperature=self._settings.llm_synthesis_temperature,
            reasoning_effort=self._settings.effective_synthesis_reasoning,
            call_index=call_index,
            schema_error_label="Synthesis output",
        )

    async def analyze_learning(
        self,
        *,
        system_prompt: str,
        user_content: str,
        response_model: type[ModelT],
        call_index: int,
    ) -> tuple[ModelT, TokenUsageRecord]:
        return await self.generate_json(
            system_prompt=system_prompt,
            user_content=user_content,
            response_model=response_model,
            model=self._settings.llm_analysis_model,
            temperature=self._settings.llm_analysis_temperature,
            reasoning_effort=self._settings.effective_analysis_reasoning,
            call_index=call_index,
            schema_error_label="Learning analysis output",
        )
