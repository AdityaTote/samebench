import asyncio
import math

import httpx
from pydantic import BaseModel, StrictFloat, ValidationError

from src.worker.error import IngestionError
from src.worker.schema import PROFILE
from src.worker.utils import retry_delay

GEMINI_MODEL = "gemini-embedding-2"
GEMINI_DIMENSIONS = 768


class EmbeddingBody(BaseModel):
    values: list[StrictFloat]


class EmbeddingResponse(BaseModel):
    embedding: EmbeddingBody


class ErrorDetail(BaseModel):
    reason: str = ""


class GoogleError(BaseModel):
    details: tuple[ErrorDetail, ...] = ()


class ErrorResponse(BaseModel):
    error: GoogleError


def bad_credentials(response: httpx.Response) -> bool:
    if response.status_code != 400:
        return response.status_code in {401, 403, 404}
    try:
        error = ErrorResponse.model_validate_json(response.content).error
    except ValidationError:
        return False
    return any(detail.reason.startswith("API_KEY_") for detail in error.details)


def validate_vector(vector: list[float]) -> list[float]:
    if len(vector) != GEMINI_DIMENSIONS or any(
        not math.isfinite(value) or abs(value) > 1e10 for value in vector
    ):
        raise IngestionError(
            "INVALID_VECTOR", "The provider returned an incompatible embedding.", retryable=True
        )
    if math.hypot(*vector) < 1e-30:
        raise IngestionError(
            "INVALID_VECTOR", "The provider returned an empty embedding.", retryable=True
        )
    return vector


class Gemini:
    def __init__(
        self,
        client: httpx.AsyncClient,
        key: str,
        *,
        model: str = GEMINI_MODEL,
        dimensions: int = GEMINI_DIMENSIONS,
        timeout_seconds: float = 25,
        profile: str = PROFILE,
    ) -> None:
        if model != GEMINI_MODEL or dimensions != GEMINI_DIMENSIONS or profile != PROFILE:
            raise ValueError("Embedding configuration must match the shared retrieval profile")
        self.model = model
        self.dimensions = dimensions
        self.timeout_seconds = timeout_seconds
        self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
        self.client = client
        self.key = key
        self.config_invalid = False

    async def embed(self, text: str) -> list[float]:
        try:
            async with asyncio.timeout(self.timeout_seconds):
                response = await self.client.post(
                    self.url,
                    headers={"x-goog-api-key": self.key},
                    json={
                        "model": f"models/{self.model}",
                        "content": {"parts": [{"text": text}]},
                        "outputDimensionality": self.dimensions,
                    },
                )
        except (httpx.RequestError, TimeoutError) as exc:
            raise IngestionError(
                "EMBEDDING_UNAVAILABLE", "Embedding request failed.", retryable=True
            ) from exc
        if bad_credentials(response):
            self.config_invalid = True
            raise IngestionError(
                "EMBEDDING_CONFIGURATION",
                "Embedding provider configuration must be corrected.",
                retryable=True,
            )
        if not response.is_success:
            raise IngestionError(
                "EMBEDDING_UNAVAILABLE",
                "The embedding request was rejected.",
                retryable=response.status_code in {408, 429} or response.status_code >= 500,
                retry_after=retry_delay(response.headers.get("Retry-After")),
            )
        try:
            return validate_vector(
                EmbeddingResponse.model_validate_json(response.content).embedding.values
            )
        except ValidationError as exc:
            raise IngestionError(
                "INVALID_VECTOR",
                "The provider returned an invalid embedding response.",
                retryable=True,
            ) from exc
