"""Non-streaming HTTPS chat completion client for Sarvam 105B / OpenAI-compatible APIs."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Protocol

import httpx
import structlog

from src.config import Settings
from src.worker.error import PermanentTaskError, TransientTaskError

logger = structlog.get_logger(__name__)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class LLMResult:
    """Validated completion text and provider token usage."""

    content: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    request_id: str | None = None


class LLMClientProtocol(Protocol):
    """Narrow boundary used by study_report and learning_analysis services."""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_content: str,
        model: str,
        temperature: float,
        reasoning_effort: str | None,
        max_tokens: int,
    ) -> LLMResult: ...


def extract_json_object(raw: str) -> dict[str, object]:
    """Parse a JSON object from raw model text, stripping optional markdown fences."""
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = _CODE_FENCE_RE.sub("", cleaned).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        # Attempt to locate the outermost JSON object if the model emitted brief framing text.
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise TransientTaskError("LLM_INVALID_JSON", "Model output was not valid JSON") from exc
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as inner_exc:
            raise TransientTaskError(
                "LLM_INVALID_JSON", "Model output was not valid JSON"
            ) from inner_exc
    if not isinstance(parsed, dict):
        raise TransientTaskError("LLM_INVALID_JSON", "Model output must be a JSON object")
    return parsed


class LLMClient:
    """Non-streaming OpenAI-compatible chat completion client (defaults to Sarvam v2)."""

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http_client
        self._settings = settings
        self._base_url = settings.llm_base_url.rstrip("/")

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_content: str,
        model: str,
        temperature: float,
        reasoning_effort: str | None,
        max_tokens: int,
    ) -> LLMResult:
        api_key = self._settings.llm_api_key.get_secret_value().strip()
        if not api_key:
            raise PermanentTaskError("LLM_NOT_CONFIGURED", "LLM API key is not configured")

        url = f"{self._base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self._settings.llm_auth_header == "api-subscription-key":
            headers["api-subscription-key"] = api_key
        else:
            headers["Authorization"] = f"Bearer {api_key}"

        payload: dict[str, object] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if reasoning_effort is not None:
            payload["reasoning_effort"] = reasoning_effort

        try:
            resp = await self._http.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise TransientTaskError("LLM_TIMEOUT", "LLM request timed out") from exc
        except httpx.RequestError as exc:
            raise TransientTaskError("LLM_NETWORK_ERROR", "LLM network request failed") from exc

        if resp.status_code in (408, 429) or 500 <= resp.status_code < 600:
            raise TransientTaskError(
                "LLM_UPSTREAM_RETRYABLE",
                f"LLM provider returned HTTP {resp.status_code}",
            )
        if resp.status_code >= 400:
            raise PermanentTaskError(
                "LLM_UPSTREAM_REJECTED",
                f"LLM provider rejected request with HTTP {resp.status_code}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise TransientTaskError(
                "LLM_INVALID_RESPONSE", "LLM provider returned non-JSON response"
            ) from exc

        request_id = resp.headers.get("x-request-id") or (
            str(body["id"]) if isinstance(body.get("id"), str) else None
        )
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        input_tokens = int(usage.get("prompt_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or 0)
        completion_details = usage.get("completion_tokens_details")
        reasoning_tokens = (
            int(completion_details.get("reasoning_tokens") or 0)
            if isinstance(completion_details, dict)
            else None
        )

        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            logger.warning(
                "llm_empty_response",
                reason="no_choices",
                provider=self._settings.llm_provider,
                model=model,
                reasoning_effort=reasoning_effort,
                max_tokens=max_tokens,
                choices_count=len(choices) if isinstance(choices, list) else -1,
                prompt_tokens=input_tokens,
                completion_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                request_id=request_id,
            )
            raise TransientTaskError("LLM_EMPTY_RESPONSE", "LLM response contained no choices")
        first_choice = choices[0] if isinstance(choices[0], dict) else {}
        finish_reason = first_choice.get("finish_reason")
        message = first_choice.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        reasoning_content = message.get("reasoning_content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            logger.warning(
                "llm_empty_response",
                reason="empty_content",
                provider=self._settings.llm_provider,
                model=model,
                reasoning_effort=reasoning_effort,
                max_tokens=max_tokens,
                finish_reason=finish_reason,
                content_type=type(content).__name__,
                content_len=len(content) if isinstance(content, str) else 0,
                has_reasoning_content=isinstance(reasoning_content, str)
                and bool(reasoning_content.strip()),
                reasoning_len=len(reasoning_content) if isinstance(reasoning_content, str) else 0,
                prompt_tokens=input_tokens,
                completion_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                request_id=request_id,
            )
            raise TransientTaskError("LLM_EMPTY_RESPONSE", "LLM response content was empty")

        return LLMResult(
            content=content,
            provider=self._settings.llm_provider,
            model=model,
            input_tokens=max(0, input_tokens),
            output_tokens=max(0, output_tokens),
            request_id=request_id,
        )
