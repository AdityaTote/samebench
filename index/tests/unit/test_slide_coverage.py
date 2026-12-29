import io
from typing import cast
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4
from zipfile import ZipFile

import pytest

pytest.importorskip("pptx")
from PIL import Image
from pptx import Presentation
from pptx.chart.data import ChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.presentation import Presentation as Deck
from pptx.shapes.graphfrm import GraphicFrame
from pptx.util import Emu, Inches

from src.worker.error import IngestionError
from src.worker.extraction import parser
from src.worker.extraction.schema import Block, Extraction, Location
from src.worker.schema import PROFILE
from src.worker.service import Ingestion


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


def test_decorative_border_and_marked_art_do_not_block_text() -> None:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    assert slide.shapes.title
    slide.shapes.title.text = "Cache policy"
    slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(7), Inches(10), Inches(0.01))
    assert extract(deck).coverage == "complete"
    slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(1), Inches(1), Inches(1), Inches(1))
    assert extract(deck).coverage == "partial"
    raw = io.BytesIO()
    deck.save(raw)
    decorated = rewrite_slide(
        raw,
        b'<p:cNvPr id="5" name="Oval 4"/>',
        b'<p:cNvPr id="5" name="Oval 4"><a:extLst><a:ext uri="{C183D7F6-B498-43B3-948B-1728B52AA6E4}">'
        b'<adec:decorative xmlns:adec="http://schemas.microsoft.com/office/drawing/2017/decorative" val="1"/>'
        b"</a:ext></a:extLst></p:cNvPr>",
    )
    result = parser.office(decorated)
    assert result.coverage == "complete"
    assert [b.text for b in result.blocks] == ["Cache policy"]


def rewrite_slide(raw: io.BytesIO, old: bytes, new: bytes) -> bytes:
    output = io.BytesIO()
    with ZipFile(raw) as source, ZipFile(output, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "ppt/slides/slide1.xml":
                assert old in content
                content = content.replace(old, new, 1)
            target.writestr(name, content)
    return output.getvalue()


@pytest.mark.parametrize("placeholder", [False, True])
@pytest.mark.parametrize(
    "kind",
    [XL_CHART_TYPE.COLUMN_CLUSTERED, XL_CHART_TYPE.LINE, XL_CHART_TYPE.PIE, XL_CHART_TYPE.AREA],
)
def test_sales_chart(placeholder: bool, kind: XL_CHART_TYPE) -> None:
    result = sales_chart(kind, placeholder)
    assert result.coverage == "complete"
    (table,) = [b for b in result.blocks if b.kind == "table"]
    assert table.location.slide == 1
    assert table.text == "Sales\nCategory\tRevenue\nJanuary\t0\nFebruary\t-12.5"


def sales_chart(kind: XL_CHART_TYPE, placeholder: bool, missing: bool = False) -> Extraction:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    assert slide.shapes.title
    slide.shapes.title.text = "Quarterly review"
    data = ChartData()
    data.categories = ["January", "February"]
    data.add_series("Revenue", (0, None if missing else -12.5))  # pyright: ignore[reportUnknownMemberType]
    # python-pptx annotates add_chart as Chart but returns the containing frame.
    frame = slide.shapes.add_chart(kind, Inches(1), Inches(1), Inches(6), Inches(4), data)
    chart = cast(GraphicFrame, frame).chart
    chart.has_title = True
    chart.chart_title.text_frame.text = "Sales"
    raw = io.BytesIO()
    deck.save(raw)
    if placeholder:
        return parser.office(
            rewrite_slide(
                raw,
                b"<p:nvPr/></p:nvGraphicFramePr>",
                b'<p:nvPr><p:ph type="chart" idx="1"/></p:nvPr></p:nvGraphicFramePr>',
            )
        )
    return parser.office(raw.getvalue())


def test_incomplete_or_unsupported_placeholder_chart_is_partial() -> None:
    for result in (
        sales_chart(XL_CHART_TYPE.LINE, True, True),
        sales_chart(XL_CHART_TYPE.RADAR, True),
    ):
        assert result.coverage == "partial"
        assert "UNSUPPORTED_SLIDE_VISUAL" in result.warnings
        assert all(b.kind != "table" for b in result.blocks)


@pytest.mark.parametrize("missing", [True, False])
async def test_chart_publication_gate(missing: bool) -> None:
    evidence = sales_chart(XL_CHART_TYPE.LINE, True, missing)
    claim = Mock(title="Sales deck")
    claim.event.workspace_id = uuid4()
    claim.event.source_id = uuid4()
    claim.event.version = 1
    claim.revision.id = uuid4()
    claim.revision.embedding_profile = PROFILE
    claim.revision.input_kind = "upload"
    claim.revision.manifest_ref = None
    storage = AsyncMock()
    storage.put_artifact.return_value = "manifest"
    repository = AsyncMock()
    embed = AsyncMock(return_value=[0.0] * 768)
    ingestion = Ingestion(Mock(), storage, repository, embed)
    publication = AsyncMock()

    def remaining(_claim: object, _key: str, batch: list[object]) -> list[object]:
        return batch

    publication.remaining.side_effect = remaining
    ingestion.publication = publication
    with (
        patch.object(ingestion, "acquire", return_value=(b"deck", evidence.mime_type, None, None)),
        patch("src.worker.service.extract", return_value=evidence),
    ):
        if missing:
            with pytest.raises(IngestionError) as failure:
                await ingestion.process(claim)
            assert failure.value.code == "INSUFFICIENT_COVERAGE"
            embed.assert_not_awaited()
            publication.publish.assert_not_awaited()
        else:
            assert await ingestion.process(claim) == "completed"
            publication.publish.assert_awaited_once()
            assert any(
                "February" in call.args[0] and "-12.5" in call.args[0]
                for call in embed.await_args_list
            )
