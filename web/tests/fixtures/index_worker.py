"""Local browser test only: keep Index real and replace the embedding call."""

import uvicorn
from src.main import app
from src.worker.error import IngestionError
from src.worker.indexing.embed import LocalEmbedding


async def fixture_embedding(_embedding: LocalEmbedding, text: str) -> list[float]:
    if "synthetic replacement failure" in text:
        raise IngestionError("FIXTURE_FAILURE", "Synthetic embedding failure.")
    return [1.0] + [0.0] * 767


if __name__ == "__main__":
    LocalEmbedding.__init__ = lambda self, directory: None
    LocalEmbedding.embed = fixture_embedding
    uvicorn.run(app, host="127.0.0.1", port=58081, access_log=False)
