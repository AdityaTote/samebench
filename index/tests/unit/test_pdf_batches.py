from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.worker.error import IngestionError
from src.worker.extraction.router import extract_pdf_batches
from src.worker.extraction.schema import Block, Location, PdfBatch


def batch(first: int, last: int, *, partial: bool = False) -> PdfBatch:
    return PdfBatch(
        extractor="docling-2.159.2-tesseract.v1",
        content_type="document",
        mime_type="application/pdf",
        first_page=first,
        last_page=last,
        coverage="partial" if partial else "complete",
        blocks=[
            Block(
                id=f"pdf-{first}:table",
                text="row | value",
                kind="table",
                location=Location(page=first),
                additional_locations=(Location(page=last),),
            )
        ],
        ocr_units=1,
    )


async def test_259_page_pdf_resumes_completed_batches() -> None:
    saved: dict[tuple[int, int], PdfBatch] = {}

    async def load(first: int, last: int) -> PdfBatch | None:
        return saved.get((first, last))

    async def save(value: PdfBatch) -> None:
        saved[value.first_page, value.last_page] = value

    ranges = [(first, min(first + 31, 259)) for first in range(1, 260, 32)]
    failure = IngestionError("EXTRACTION_TIMEOUT", "Synthetic batch timeout", retryable=True)
    extractor = AsyncMock(side_effect=[batch(*ranges[0]), failure])
    with (
        patch("src.worker.extraction.router.pdf_page_count", AsyncMock(return_value=259)),
        patch("src.worker.extraction.router.run_pdf_batch", extractor),
    ):
        with pytest.raises(IngestionError) as error:
            await extract_pdf_batches(
                b"%PDF-",
                None,
                pdf_models=Path("models"),
                tessdata=None,
                load_batch=load,
                save_batch=save,
            )
        assert error.value.retryable
        assert list(saved) == [ranges[0]]
        extractor.reset_mock(side_effect=True)
        extractor.side_effect = [batch(*value) for value in ranges[1:]]
        result = await extract_pdf_batches(
            b"%PDF-",
            None,
            pdf_models=Path("models"),
            tessdata=None,
            load_batch=load,
            save_batch=save,
        )
    assert len(saved) == 9
    assert [call.args[2:4] for call in extractor.await_args_list] == ranges[1:]
    assert [block.location.page for block in result.blocks] == [first for first, _ in ranges]
    assert result.blocks[-1].additional_locations[0].page == 259
    assert result.ocr_units == 9
    assert result.coverage == "complete"


async def test_partial_pdf_batch_is_not_checkpointed() -> None:
    save = AsyncMock()
    with (
        patch("src.worker.extraction.router.pdf_page_count", AsyncMock(return_value=33)),
        patch(
            "src.worker.extraction.router.run_pdf_batch",
            AsyncMock(return_value=batch(1, 32, partial=True)),
        ),
    ):
        with pytest.raises(IngestionError) as error:
            await extract_pdf_batches(
                b"%PDF-", None, pdf_models=Path("models"), tessdata=None, save_batch=save
            )
    assert error.value.code == "INSUFFICIENT_COVERAGE"
    save.assert_not_awaited()


async def test_pdf_page_limit_and_invalid_ranges() -> None:
    with patch("src.worker.extraction.router.run_parser_raw", AsyncMock(return_value=b"1001")):
        with pytest.raises(IngestionError) as error:
            await extract_pdf_batches(b"%PDF-", None, pdf_models=Path("models"), tessdata=None)
    assert error.value.code == "PDF_PAGE_LIMIT"
    with pytest.raises(ValueError, match="outside requested page range"):
        PdfBatch.model_validate({**batch(33, 33).model_dump(), "first_page": 1, "last_page": 32})
