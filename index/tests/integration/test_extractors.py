import asyncio
import io
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from src.worker.extraction.render import render_snapshot
from src.worker.extraction.router import pdf_page_count, run_parser, run_pdf_batch
from src.worker.extraction.web import SnapshotMetadata

try:
    from docx import Document
    from PIL import Image, ImageDraw, ImageFont
    from pptx import Presentation
    from pptx.chart.data import ChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Emu
except ImportError:
    pytest.skip("Requires the document parser extras", allow_module_level=True)

try:
    import pypdfium2  # pyright: ignore[reportMissingTypeStubs]
except ImportError:
    pypdfium2 = None

TESSDATA = Path(os.environ["INDEX_TEST_TESSDATA"]) if "INDEX_TEST_TESSDATA" in os.environ else None
PDF_MODELS = (
    Path(os.environ["INDEX_TEST_PDF_MODELS"]) if "INDEX_TEST_PDF_MODELS" in os.environ else None
)
BROWSER = Path(os.environ["INDEX_TEST_BROWSER"]) if "INDEX_TEST_BROWSER" in os.environ else None


@pytest.mark.skipif(TESSDATA is None, reason="Requires the parser sandbox and test OCR packs")
async def test_office_html_and_image_in_sandbox() -> None:
    doc = Document()
    doc.add_heading("Cache policy", level=1)
    doc.add_paragraph("TTL keeps old data within the allowed window.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Unit"
    table.cell(1, 0).text = "TTL"
    table.cell(1, 1).text = "seconds"
    raw = io.BytesIO()
    doc.save(raw)
    word = await run_parser("office", raw.getvalue(), None, tessdata=TESSDATA)
    assert [block.kind for block in word.blocks] == ["heading", "paragraph", "table"]
    assert word.blocks[2].text == "Metric\tUnit\nTTL\tseconds"
    assert word.blocks[2].location.element == 3

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    assert slide.shapes.title
    slide.shapes.title.text = "Cache policy"
    notes = slide.notes_slide.notes_text_frame
    assert notes
    notes.text = "Remember to measure stale data."
    chart = ChartData()
    chart.categories = ["Before", "After"]
    chart.add_series("Hits", (50, 80))  # pyright: ignore[reportUnknownMemberType]
    chart.add_series("Misses", (50, 20))  # pyright: ignore[reportUnknownMemberType]
    slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Emu(0), Emu(0), Emu(3000000), Emu(2000000), chart
    )
    raw = io.BytesIO()
    deck.save(raw)
    slides = await run_parser("office", raw.getvalue(), None, tessdata=TESSDATA)
    assert any("stale data" in block.text and block.location.slide == 1 for block in slides.blocks)

    assert slides.coverage == "complete"
    assert any(
        block.kind == "table"
        and block.repeat_header_rows == 1
        and block.text == "Category\tHits\tMisses\nBefore\t50\t50\nAfter\t80\t20"
        for block in slides.blocks
    )

    site = await run_parser(
        "html",
        b"<html><main><h1>Caches</h1><p>Fresh data makes caches useful for learners.</p></main></html>",
        "https://example.com/cache",
        tessdata=TESSDATA,
    )
    assert any("Fresh data" in block.text for block in site.blocks)
    assert all(block.location.url == "https://example.com/cache" for block in site.blocks)

    screenshot = Image.new("RGB", (650, 160), "white")
    ImageDraw.Draw(screenshot).text(
        (42, 35), "Cache policy TTL", fill="black", font=ImageFont.load_default(size=56)
    )
    bitmap = io.BytesIO()
    screenshot.save(bitmap, format="PNG")
    slide.shapes.add_picture(bitmap, Emu(0), Emu(0))
    presentation = io.BytesIO()
    deck.save(presentation)
    result = await run_parser("office", presentation.getvalue(), None, tessdata=TESSDATA)
    assert result.ocr_units == 1
    assert any(
        b.method == "ocr" and b.location.slide == 1 and "cache" in b.text.lower()
        for b in result.blocks
    )

    # Store it rotated and require OCR regions in the stored pixels, not the corrected pixels.
    screenshot = screenshot.transpose(Image.Transpose.ROTATE_90)
    exif = screenshot.getexif()
    exif[274] = 6
    raw = io.BytesIO()
    screenshot.save(raw, format="JPEG", exif=exif)
    screenshot_result = await run_parser("image", raw.getvalue(), None, tessdata=TESSDATA)
    block = screenshot_result.blocks[0]
    assert "cache" in block.text.lower() and block.method == "ocr"
    assert block.location.region is not None
    assert block.location.region.right <= 160 and block.location.region.bottom <= 650


def sample_pdf(scan: bytes | None = None) -> bytes:
    stream = (
        b"q 612 0 0 792 0 0 cm /Scan Do Q BT /F1 10 Tf 72 28 Td (Page 1) Tj ET"
        if scan
        else b"BT /F1 20 Tf 72 680 Td (Cache policy keeps data fresh.) Tj ET"
    )
    xobjects = b" /XObject << /Scan 6 0 R >>" if scan else b""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources "
        b"<< /Font << /F1 4 0 R >>%s >> /Contents 5 0 R >>" % xobjects,
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    if scan:
        objects.append(
            b"<< /Type /XObject /Subtype /Image /Width 850 /Height 1100 "
            b"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\n"
            b"stream\n%s\nendstream" % (len(scan), scan)
        )
    content = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for ordinal, item in enumerate(objects, 1):
        offsets.append(len(content))
        content.extend(b"%d 0 obj\n%s\nendobj\n" % (ordinal, item))
    xref = len(content)
    content.extend(b"xref\n0 %d\n0000000000 65535 f \n" % len(offsets))
    for offset in offsets[1:]:
        content.extend(b"%010d 00000 n \n" % offset)
    content.extend(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets), xref)
    )
    return bytes(content)


@pytest.mark.skipif(
    PDF_MODELS is None or TESSDATA is None, reason="Requires offline Docling and OCR assets"
)
async def test_pdf_native_scanned_and_mixed_in_sandbox() -> None:
    scan = Image.new("RGB", (850, 1100), "white")
    ImageDraw.Draw(scan).text(
        (68, 180),
        "Cache policy keeps data fresh.",
        fill="black",
        font=ImageFont.load_default(size=42),
    )
    raw = io.BytesIO()
    scan.save(raw, format="PDF")
    jpeg = io.BytesIO()
    scan.save(jpeg, format="JPEG")
    native, scanned = await asyncio.gather(
        *(
            run_parser("pdf", source, None, pdf_models=PDF_MODELS, tessdata=TESSDATA)
            for source in (sample_pdf(), raw.getvalue())
        )
    )
    mixed = await run_parser(
        "pdf", sample_pdf(jpeg.getvalue()), None, pdf_models=PDF_MODELS, tessdata=TESSDATA
    )
    for extraction in (native, scanned, mixed):
        assert extraction.coverage == "complete"
        text = next(block for block in extraction.blocks if "data fresh" in block.text)
        assert text.location.page == 1 and text.location.region is not None
    assert native.ocr_units == 0
    assert scanned.ocr_units == 1
    assert mixed.ocr_units == 1


@pytest.mark.skipif(BROWSER is None, reason="Requires sandboxed Chromium executable")
async def test_browser_render_and_bridge_in_sandbox() -> None:
    assert BROWSER is not None
    requested: list[str] = []

    async def fake_download(
        address: str, _limit: int, *, origin: object = None
    ) -> tuple[SnapshotMetadata, bytes]:
        requested.append(address)
        assert str(origin) == "https://example.com"
        if address == "https://example.com/app.js":
            return (
                SnapshotMetadata(url=address, mime_type="application/javascript"),
                b'document.getElementById("app").textContent="rendered-from-bridge";',
            )
        raise AssertionError(f"unexpected bridge fetch: {address}")

    html = (
        b"<html><body>"
        b'<div id="app">before</div>'
        b'<script src="/app.js"></script>'
        b'<script>fetch("https://other.example/data").catch(() => {});</script>'
        b"</body></html>"
    )
    with patch("src.worker.extraction.render.download", side_effect=fake_download):
        # Deliberately omit the trailing slash to cover browser URL normalization.
        rendered = await render_snapshot(
            SnapshotMetadata(url="https://example.com", mime_type="text/html"), html, BROWSER
        )
    assert b"rendered-from-bridge" in rendered
    assert "https://example.com/app.js" in requested


@pytest.mark.skipif(
    PDF_MODELS is None or TESSDATA is None or pypdfium2 is None,
    reason="Requires offline PDF assets",
)
async def test_pdf_range_preserves_original_page_in_sandbox() -> None:
    assert PDF_MODELS is not None and pypdfium2 is not None
    with pypdfium2.PdfDocument(sample_pdf()) as source, pypdfium2.PdfDocument.new() as document:
        document.import_pages(source)  # pyright: ignore[reportUnknownMemberType]
        document.import_pages(source)  # pyright: ignore[reportUnknownMemberType]
        raw = io.BytesIO()
        document.save(raw)  # pyright: ignore[reportUnknownMemberType]
    content = raw.getvalue()
    assert await pdf_page_count(content, PDF_MODELS, TESSDATA) == 2
    output = await run_pdf_batch(content, None, 2, 2, pdf_models=PDF_MODELS, tessdata=TESSDATA)
    assert output.coverage == "complete"
    assert output.blocks
    assert all(block.location.page == 2 for block in output.blocks)
