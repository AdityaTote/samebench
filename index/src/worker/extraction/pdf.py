import io
import sys
from pathlib import Path
from typing import Literal

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.backend_options import ThreadedDoclingParseBackendOptions
from docling.datamodel.base_models import ConversionStatus, DocumentStream, InputFormat
from docling.datamodel.pipeline_options import OcrMode, PdfPipelineOptions, TesseractCliOcrOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc.items.code import CodeItem
from docling_core.types.doc.items.node import DocItem
from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.text import (
    FormulaItem,
    ListItem,
    SectionHeaderItem,
    TextItem,
    TitleItem,
)
from docling_core.types.doc.labels import DocItemLabel
from PIL import ImageOps

from src.worker.extraction.runner import extract_from_stdin, limit_resources, tesseract_available
from src.worker.extraction.schema import Block, Extraction, Location, Region


def converter() -> DocumentConverter:
    pipeline = PdfPipelineOptions(
        artifacts_path=Path("/models"),
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=1),
        document_timeout=115,
        enable_remote_services=False,
        generate_parsed_pages=True,
        generate_page_images=True,
        images_scale=0.5,
        max_pages_in_flight=2,
        queue_max_size=2,
        ocr_batch_size=1,
        layout_batch_size=1,
        table_batch_size=1,
        ocr_options=TesseractCliOcrOptions(
            lang=["eng", "hin", "mar"],
            mode=OcrMode.PDF_AWARE_LAYOUT_REGIONS,
            replace_broken_text_layer=True,
            scale=2,
        ),
    )
    backend = ThreadedDoclingParseBackendOptions(
        enable_remote_fetch=False,
        enable_local_fetch=False,
        kind="threaded-docling-parse",
        enforce_same_font=False,
        include_bitmap_images=False,
        max_image_pixels=15_000_000,
        render_pages=True,
        render_scale=1,
        release_native_memory_every_n_pages=16,
        parser_threads=1,
        max_concurrent_results=1,
        do_char_normalization=False,
    )
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline, backend_options=backend)
        },
    )


def extract_pdf(raw: bytes, url: str | None) -> Extraction:
    result = converter().convert(
        DocumentStream(name="source.pdf", stream=io.BytesIO(raw)),
        max_num_pages=32,
        max_file_size=50 * 1024**2,
        raises_on_error=False,
    )
    document = result.document
    warnings: set[str] = set()
    if result.status != ConversionStatus.SUCCESS:
        warnings.add("INCOMPLETE_PDF")

    ocr_pages: set[int] = set()
    mixed_pages: set[int] = set()
    for page in result.pages:
        if page.parsed_page:
            cells = [cell for cell in page.parsed_page.textline_cells if cell.text.strip()]
            if any(cell.from_ocr for cell in cells):
                ocr_pages.add(page.page_no)
                if any(not cell.from_ocr for cell in cells):
                    mixed_pages.add(page.page_no)

    blocks: list[Block] = []
    covered: set[int] = set()
    headings: dict[int, str] = {}
    for item, _ in document.iterate_items():
        kind: Literal["heading", "paragraph", "code", "list", "table"]
        if not isinstance(item, DocItem) or item.label in {
            DocItemLabel.PAGE_HEADER,
            DocItemLabel.PAGE_FOOTER,
        }:
            continue
        if isinstance(item, TableItem):
            kind = "table"
            text = item.export_to_markdown(doc=document)
        elif isinstance(item, TextItem):
            text = item.text
            if isinstance(item, SectionHeaderItem) and text.strip():
                kind = "heading"
                headings = {level: title for level, title in headings.items() if level < item.level}
                headings[item.level] = text
            elif isinstance(item, TitleItem) and text.strip():
                kind = "heading"
                headings = {0: text}
            elif isinstance(item, CodeItem):
                kind = "code"
            elif isinstance(item, ListItem):
                kind = "list"
            else:
                kind = "paragraph"
        else:
            continue
        if isinstance(item, FormulaItem) and not text.strip():
            warnings.add("UNREADABLE_FORMULA")
        if not text.strip() or not item.prov:
            continue
        if "\ufffd" in text:
            warnings.add("UNREADABLE_TEXT")

        spans: list[Location] = []
        methods: set[str] = set()
        for prov in item.prov:
            page = document.pages.get(prov.page_no)
            if page is None:
                warnings.add("MISSING_PDF_PAGE")
                continue
            bounds = prov.bbox.to_top_left_origin(page.size.height)
            left, top = max(0, bounds.l), max(0, bounds.t)
            right, bottom = min(page.size.width, bounds.r), min(page.size.height, bounds.b)
            region = (
                Region(left=left, top=top, right=right, bottom=bottom, units="points")
                if left < right and top < bottom
                else None
            )
            spans.append(
                Location(
                    page=prov.page_no,
                    url=url,
                    region=region,
                    section=" / ".join(headings.values()) or None,
                )
            )
            covered.add(prov.page_no)
            methods.add(
                "mixed"
                if prov.page_no in mixed_pages
                else "ocr"
                if prov.page_no in ocr_pages
                else "native"
            )
        if spans:
            method: Literal["native", "ocr", "mixed"] = (
                "native" if methods == {"native"} else "ocr" if methods == {"ocr"} else "mixed"
            )
            blocks.append(
                Block(
                    id=item.self_ref,
                    kind=kind,
                    text=text,
                    headings=tuple(headings.values()),
                    method=method,
                    location=spans[0],
                    additional_locations=tuple(spans[1:]),
                )
            )
    for page_no, page in document.pages.items():
        if page_no not in covered:
            rendered = page.image.pil_image if page.image is not None else None
            if rendered is None or sum(ImageOps.grayscale(rendered).histogram()[:250]):
                warnings.add("MISSING_PAGE_EVIDENCE")
    return Extraction(
        extractor="docling-2.159.2-tesseract.v1",
        content_type="document",
        mime_type="application/pdf",
        blocks=blocks,
        coverage="partial" if warnings else "complete",
        warnings=sorted(warnings),
        ocr_units=len(ocr_pages),
    )


def main() -> int:
    if sys.argv[1] == "check-pdf":
        limit_resources(memory_mib=4096, seconds=50)
        if not tesseract_available():
            return 3
        converter().initialize_pipeline(InputFormat.PDF)
        return 0
    limit_resources(memory_mib=4096, seconds=125)
    return extract_from_stdin(lambda raw, metadata: extract_pdf(raw, metadata.url or None))


if __name__ == "__main__":
    sys.exit(main())
