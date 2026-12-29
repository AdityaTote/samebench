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
from src.worker.indexing.chunk import MAX_INPUT_BYTES, build_manifest, format_passage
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


def labeled_arrow_deck() -> Deck:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    assert slide.shapes.title
    slide.shapes.title.text = "Replication"
    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1))
    box.text = "Send updates to the replica."
    return deck


def add_labeled_arrow(deck: Deck) -> None:
    slide = deck.slides[0]
    arrow = slide.shapes.add_shape(
        MSO_SHAPE.RIGHT_ARROW, Inches(1), Inches(3), Inches(2), Inches(1)
    )
    arrow.text = "Primary to replica"


def test_arrow_geometry_is_incomplete_even_with_a_label() -> None:
    deck = labeled_arrow_deck()
    assert extract(deck).coverage == "complete"
    add_labeled_arrow(deck)
    result = extract(deck)
    assert result.coverage == "partial"
    assert result.warnings == ["UNSUPPORTED_SLIDE_VISUAL"]
    assert any(b.text == "Primary to replica" and b.location.slide == 1 for b in result.blocks)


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


@pytest.mark.parametrize("has_title", [True, False])
def test_long_chart_passages_repeat_headers(has_title: bool) -> None:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    assert slide.shapes.title
    slide.shapes.title.text = "Quarterly review"
    chart_data = ChartData()
    labels = [f"Product line {i:03} — Région Nord" for i in range(120)]
    chart_data.categories = labels
    chart_data.add_series("Return rate", [0.25] * 120)  # pyright: ignore[reportUnknownMemberType]
    chart_data.add_series("On-time rate", [0.75] * 120)  # pyright: ignore[reportUnknownMemberType]
    frame = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(6), Inches(4), chart_data
    )
    chart = cast(GraphicFrame, frame).chart
    if has_title:
        chart.has_title = True
        chart.chart_title.text_frame.text = "Product performance"

    extraction = extract(deck)
    manifest = build_manifest(chart_claim(), extraction, "fixture", None)
    tables = [p for p in manifest.passages if p.evidence_kind == "table"]
    expected_header = ["Category\tReturn rate\tOn-time rate"]
    if has_title:
        expected_header.insert(0, "Product performance")
    assert len(tables) > 1
    rows: list[str] = []
    for passage in tables:
        lines = passage.content.splitlines()
        assert lines[: len(expected_header)] == expected_header
        assert all(header in passage.search_text for header in expected_header)
        assert len(format_passage(manifest.title, passage.search_text).encode()) <= MAX_INPUT_BYTES
        assert [location.slide for location in passage.locations] == [1]
        rows.extend(lines[len(expected_header) :])
    assert rows == [f"{label}\t0.25\t0.75" for label in labels]


def test_chart_row_too_large_fails_instead_of_detaching_header() -> None:
    evidence = sales_chart(XL_CHART_TYPE.LINE, False)
    table = next(block for block in evidence.blocks if block.kind == "table")
    table.text = table.text.replace("February", "図" * MAX_INPUT_BYTES)
    with pytest.raises(IngestionError) as exc:
        build_manifest(chart_claim(), evidence, "fixture", None)
    assert exc.value.code == "INSUFFICIENT_COVERAGE"


def chart_claim() -> Mock:
    claim = Mock(title="Sales deck")
    claim.event.workspace_id = uuid4()
    claim.event.source_id = uuid4()
    claim.event.version = 1
    claim.revision.id = uuid4()
    claim.revision.embedding_profile = PROFILE
    claim.revision.input_kind = "upload"
    claim.revision.manifest_ref = None
    return claim


@pytest.mark.parametrize("fixture", ["missing_chart_value", "complete_chart", "labeled_arrow"])
async def test_slide_publication_gate(fixture: str) -> None:
    if fixture == "labeled_arrow":
        deck = labeled_arrow_deck()
        add_labeled_arrow(deck)
        evidence = extract(deck)
    else:
        evidence = sales_chart(XL_CHART_TYPE.LINE, True, fixture == "missing_chart_value")
    claim = chart_claim()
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
        if fixture != "complete_chart":
            with pytest.raises(IngestionError) as failure:
                await ingestion.process(claim)
            assert failure.value.code == "INSUFFICIENT_COVERAGE"
            repository.record_extraction.assert_awaited_once_with(claim, evidence)
            storage.put_artifact.assert_not_awaited()
            embed.assert_not_awaited()
            publication.publish.assert_not_awaited()
        else:
            assert await ingestion.process(claim) == "completed"
            publication.publish.assert_awaited_once()
            assert any(
                "February" in call.args[0] and "-12.5" in call.args[0]
                for call in embed.await_args_list
            )
