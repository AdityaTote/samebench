import io
from unittest.mock import Mock

import pytest

pytest.importorskip("pptx")
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.presentation import Presentation as Deck
from pptx.util import Emu

from src.worker.extraction import parser
from src.worker.extraction.schema import Block, Extraction, Location


def extract(deck: Deck) -> Extraction:
    stream = io.BytesIO()
    deck.save(stream)
    return parser.office(stream.getvalue())


def test_slide_connector_marks_partial():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    assert slide.shapes.title
    slide.shapes.title.text = "Cache"
    assert extract(deck).coverage == "complete"
    slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Emu(0), Emu(0), Emu(100), Emu(100))
    result = extract(deck)
    assert result.coverage == "partial"
    assert "UNSUPPORTED_SLIDE_VISUAL" in result.warnings


def test_picture_ocr_preserves_slide_and_skips_cropped_images(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    assert slide.shapes.title
    slide.shapes.title.text = "Cache"
    png = io.BytesIO()
    Image.new("RGB", (120, 120)).save(png, format="PNG")
    picture = slide.shapes.add_picture(png, Emu(0), Emu(0))
    ocr = Mock(
        return_value=Extraction(
            extractor="tesseract.v1",
            mime_type="image/png",
            content_type="image",
            blocks=[Block(id="line", kind="paragraph", text="TTL", location=Location())],
        )
    )
    monkeypatch.setattr(parser, "image", ocr)
    result = extract(deck)
    assert result.ocr_units == 1
    text = next(b for b in result.blocks if b.text == "TTL")
    assert text.method == "ocr" and text.location.slide == 1
    picture.crop_left = 0.25
    result = extract(deck)
    assert result.coverage == "partial"
    assert ocr.call_count == 1
    assert all(b.text != "TTL" for b in result.blocks)
