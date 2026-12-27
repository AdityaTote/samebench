"""Local browser test only: run Recall with synthetic model output."""

import asyncio

import uvicorn
from src.api.main import create_app
from src.config import get_settings
from src.service.llm import LLMService, TokenUsageRecord
from src.worker.error import PermanentTaskError


async def fixture_synthesis(_service, *, response_model, call_index, **_):
    await asyncio.sleep(8)
    return (
        response_model(
            title="Replication review",
            description="Fixture study report",
            summary="The lesson covered replication and stale reads.",
            detailed_notes_md=(
                "### Replication\n\n"
                "- Replicas can lag.\n\n"
                '<img src="https://example.invalid/raw.jpg">\n\n'
                "![No remote image](https://example.invalid/markdown.jpg)\n\n"
                "[Unsafe link](javascript:alert%281%29)"
            ),
            key_points=["Replicas can lag."],
            unresolved_questions=["When should a reader wait?"],
        ),
        TokenUsageRecord("fixture", "fixture", 0, 0, call_index),
    )


async def fixture_analysis(_service, **_):
    raise PermanentTaskError("FIXTURE_FAILURE", "Synthetic analysis failure.")


if __name__ == "__main__":
    LLMService.synthesize_report = fixture_synthesis
    LLMService.analyze_learning = fixture_analysis
    settings = get_settings()
    uvicorn.run(
        create_app(), host=settings.ops_host, port=settings.ops_port, access_log=False
    )
