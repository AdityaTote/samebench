import math
from pathlib import Path

import pytest
from samebench_e5 import E5
from yarl import URL

from src.worker.error import IngestionError
from src.worker.extraction.text import extract_text
from src.worker.extraction.web import check_url
from src.worker.indexing.chunk import semantic_boundaries, split
from src.worker.indexing.embed import validate_vector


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


async def test_local_e5_retrieval_pair() -> None:
    directory = Path("models/e5-base")
    if not (directory / "model.onnx").is_file():
        pytest.skip("Pinned E5 Base model is not provisioned")
    model = E5(directory)
    query = await model.query("चक्रवृद्धि ब्याज क्या है?")
    relevant = await model.passage(
        "title: Finance | text: Compound interest is interest on interest."
    )
    unrelated = await model.passage(
        "title: Astronomy | text: Stars emit light through nuclear fusion."
    )
    assert all(
        len(vector) == 768 and math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-6)
        for vector in (query, relevant, unrelated)
    )
    assert sum(a * b for a, b in zip(query, relevant, strict=True)) > sum(
        a * b for a, b in zip(query, unrelated, strict=True)
    )
