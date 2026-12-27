import math
from pathlib import Path

from samebench_e5 import E5

from src.worker.error import IngestionError


def validate_vector(vector: list[float]) -> list[float]:
    if len(vector) != 768 or any(not math.isfinite(value) or abs(value) > 1e10 for value in vector):
        raise IngestionError(
            "INVALID_VECTOR", "The provider returned an incompatible embedding.", retryable=True
        )
    if math.hypot(*vector) < 1e-30:
        raise IngestionError(
            "INVALID_VECTOR", "The provider returned an empty embedding.", retryable=True
        )
    return vector


class LocalEmbedding:
    def __init__(self, directory: Path) -> None:
        self.model = E5(directory)

    async def embed(self, text: str) -> list[float]:
        try:
            return validate_vector(await self.model.passage(text))
        except (RuntimeError, ValueError) as exc:
            raise IngestionError(
                "EMBEDDING_UNAVAILABLE", "Local embedding failed.", retryable=True
            ) from exc
