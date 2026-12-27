import json

import httpx
import pytest
from yarl import URL

from src.worker.error import IngestionError
from src.worker.extraction.text import extract_text
from src.worker.extraction.web import check_url
from src.worker.indexing.chunk import format_passage, semantic_boundaries, split
from src.worker.indexing.embed import Gemini, validate_vector


def test_text_preserves_structure_and_positions() -> None:
    raw = "# स्मृति\r\n\r\nTTL protects freshness.\r\n\r\n```py\r\n    x = 1\r\n```\r\n"
    blocks = extract_text(raw.encode(), "text/markdown").blocks
    assert [
        (block.kind, block.location.line_start, block.location.line_end) for block in blocks
    ] == [
        ("heading", 1, 1),
        ("paragraph", 3, 3),
        ("code", 5, 7),
    ]
    assert blocks[2].text == "```py\n    x = 1\n```"
    assert blocks[2].headings == ("स्मृति",)
    pieces = list(split("न" * 50, 14, "paragraph"))
    assert "".join(piece for _, _, piece in pieces) == "न" * 50
    assert all(len(piece.encode()) <= 14 for _, _, piece in pieces)


@pytest.mark.parametrize(
    "raw",
    [
        "http://127.0.0.1",
        "http://[::ffff:127.0.0.1]",
        "http://example.com:8080",
        "https://user@example.com",
    ],
)
def test_rejects_unsafe_remote_urls(raw: str) -> None:
    with pytest.raises(IngestionError, match="public"):
        check_url(URL(raw))


def test_rejects_incompatible_vectors() -> None:
    for vector in ([1.0] * 767, [0.0] * 768, [float("inf")] * 768):
        with pytest.raises(IngestionError):
            validate_vector(vector)


def test_semantic_shift_and_recursive_fallback() -> None:
    text = "A cache stores data. Expiry keeps it fresh. Stars emit light. Fusion powers a star."
    boundary = text.index("Stars")
    assert semantic_boundaries(text, lambda _: [0.02, 0.27, 0.04]) == (boundary,)
    assert semantic_boundaries(text, lambda _: [0.03, 0.04, 0.05]) == ()
    assert [piece for _, _, piece in split(text, 1800, "paragraph", (boundary,))] == [
        text[:boundary],
        text[boundary:],
    ]


async def test_gemini_shapes_one_document_embedding() -> None:
    text = format_passage("", "A bounded cache.")

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "unit-fixture"
        assert request.url.path.endswith("gemini-embedding-2:embedContent")
        assert json.loads(request.content) == {
            "model": "models/gemini-embedding-2",
            "content": {"parts": [{"text": "title: none | text: A bounded cache."}]},
            "outputDimensionality": 768,
        }
        return httpx.Response(200, json={"embedding": {"values": [1.0] * 768}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        assert len(await Gemini(client, "unit-fixture").embed(text)) == 768
