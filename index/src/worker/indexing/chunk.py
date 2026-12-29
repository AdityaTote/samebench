import hashlib
import re
import unicodedata
from collections.abc import Callable, Iterator
from statistics import median
from typing import Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, Field, model_validator

from src.worker.error import IngestionError
from src.worker.extraction.schema import ContentType, Extraction, Location
from src.worker.schema import PROFILE, Claim

MAX_PASSAGES = 32768
STANDARD_MAX_PASSAGES = 4096
MAX_INPUT_BYTES = 1800
SentenceDistances = Callable[[list[str]], list[float]]


class Passage(BaseModel):
    id: UUID
    ordinal: int = Field(ge=1)
    content: str = Field(min_length=1)
    search_text: str = Field(min_length=1)
    locations: list[Location] = Field(min_length=1)
    block_ids: list[str] = Field(min_length=1)
    evidence_kind: Literal["heading", "paragraph", "code", "list", "table"]
    headings: tuple[str, ...]
    method: Literal["native", "ocr", "mixed", "transcription", "caption"]
    fingerprint: str


class Manifest(BaseModel):
    schema_version: Literal["index-manifest.v1"] = "index-manifest.v1"
    workspace_id: UUID
    source_version_id: UUID
    source_id: UUID
    revision: int
    source_digest: str
    snapshot_ref: str | None
    title: str
    profile: Literal["multilingual-e5-base:768:search:v1", "gemini-embedding-2:768:search:v1"] = (
        PROFILE
    )
    extractor: str
    content_type: ContentType
    mime_type: str
    coverage: Literal["complete", "partial"]
    warnings: list[str]
    preprocessing: str = "recursive-utf8.v1"
    batch_size: Literal[8] = 8
    passages: list[Passage] = Field(min_length=1, max_length=MAX_PASSAGES)

    @model_validator(mode="after")
    def validate_passages(self) -> "Manifest":
        if self.mime_type != "application/pdf" and len(self.passages) > STANDARD_MAX_PASSAGES:
            raise ValueError("too many passages")
        for ordinal, passage in enumerate(self.passages, 1):
            document = format_passage(self.title, passage.search_text)
            fingerprint = digest(f"{self.profile}\n{document}".encode())
            if (
                passage.ordinal != ordinal
                or passage.fingerprint != fingerprint
                or passage.id != uuid5(self.source_version_id, f"{ordinal}:{fingerprint}")
                or len(document.encode()) > MAX_INPUT_BYTES
                or not passage.content.strip()
            ):
                raise ValueError("passage does not match the frozen manifest")
        return self


def format_passage(title: str, search_text: str) -> str:
    return f"title: {title or 'none'} | text: {search_text}"


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def prefix_bytes(text: str, maximum: int) -> str:
    return text.encode()[:maximum].decode("utf-8", errors="ignore")


def split(
    text: str, limit: int, kind: str, boundaries: tuple[int, ...] = ()
) -> Iterator[tuple[int, int, str]]:
    offset = 0
    while offset < len(text):
        candidate = prefix_bytes(text[offset : offset + limit], limit)
        if semantic_cut := next(
            (position for position in boundaries if offset < position <= offset + len(candidate)), 0
        ):
            end = semantic_cut
        elif offset + len(candidate) == len(text):
            end = len(text)
        else:
            cut = 0
            patterns = [r"\n"] if kind == "code" else [r"\n\n", r"[.!?।]\s", r"\n", r"\s"]
            for pattern in patterns:
                ends = [match.end() for match in re.finditer(pattern, candidate)]
                if ends and ends[-1] >= len(candidate) // 3:
                    cut = ends[-1]
                    break
            end = offset + (cut or len(candidate))
        piece = text[offset:end]
        if piece.strip():
            yield offset, end, piece
        offset = end


def split_chart(text: str, limit: int, header_rows: int) -> Iterator[tuple[int, int, str]]:
    lines = text.split("\n")
    header = "\n".join(lines[:header_rows]) + "\n"
    header_bytes = len(header.encode())
    start = end = len(header)
    size = header_bytes
    for row in lines[header_rows:]:
        row_bytes = len(row.encode())
        if header_bytes + row_bytes > limit:
            raise IngestionError(
                "INSUFFICIENT_COVERAGE",
                "A chart row and its headers exceed the passage limit.",
            )
        if size + row_bytes > limit:
            yield start, end - 1, header + text[start : end - 1]
            start = end
            size = header_bytes
        end += len(row) + 1
        size += row_bytes + 1
    if start < end:
        yield start, end - 1, header + text[start : end - 1]


def semantic_boundaries(text: str, distances: SentenceDistances) -> tuple[int, ...]:
    sentences = [0, *(match.end() for match in re.finditer(r"[.!?।]\s+", text)), len(text)]
    if not 5 <= len(sentences) <= 65:
        return ()
    windows = [
        prefix_bytes(text[sentences[index] : sentences[min(index + 1, len(sentences) - 1)]], 600)
        for index in range(len(sentences) - 1)
    ]
    if not all(window.strip() for window in windows):
        return ()
    try:
        changes = distances(windows)
    except Exception:
        return ()
    if len(changes) != len(windows) - 1:
        return ()
    threshold = max(0.10, median(changes) + 0.045)
    return tuple(
        sentences[index + 1]
        for index, change in enumerate(changes)
        if change >= threshold and 1 <= index < len(changes) - 1
    )


def build_manifest(
    claim: Claim,
    extraction: Extraction,
    source_digest: str,
    snapshot_ref: str | None,
    *,
    semantic: SentenceDistances | None = None,
    semantic_version: str = "",
) -> Manifest:
    title = claim.title.strip()
    if len(title.encode()) > 512:
        raise IngestionError(
            "TITLE_TOO_LONG", "The title exceeds the supported embedding input size."
        )
    passages: list[Passage] = []
    max_passages = (
        MAX_PASSAGES if extraction.mime_type == "application/pdf" else STANDARD_MAX_PASSAGES
    )
    semantic_work = 0
    used_semantic = False
    for block in extraction.blocks:
        text = block.text.replace("\r\n", "\n").replace("\r", "\n")
        if block.kind != "code":
            text = unicodedata.normalize("NFC", text)
        heading = prefix_bytes(" / ".join(block.headings), 300)
        context = f"{heading} — " if heading else ""
        limit = MAX_INPUT_BYTES - len(format_passage(title, context).encode())
        line = block.location.line_start
        previous = 0
        boundaries: tuple[int, ...] = ()
        if (
            semantic
            and block.kind == "paragraph"
            and limit < len(text.encode()) < 16000
            and semantic_work < 16
        ):
            semantic_work += 1
            boundaries = semantic_boundaries(text, semantic)
            used_semantic |= bool(boundaries)
        pieces = (
            split_chart(text, limit, block.repeat_header_rows)
            if block.repeat_header_rows
            else split(text, limit, block.kind, boundaries)
        )
        for start, end, piece in pieces:
            ordinal = len(passages) + 1
            if ordinal > max_passages:
                raise IngestionError(
                    "TOO_MANY_PASSAGES", "Split the source into smaller documents."
                )
            search_text = context + piece
            fingerprint = digest(f"{PROFILE}\n{format_passage(title, search_text)}".encode())
            location = block.location
            if line is not None:
                line += text.count("\n", previous, start)
                row_span = text[start:end]
                location = location.model_copy(
                    update={
                        "line_start": line,
                        "line_end": line + row_span.rstrip("\n").count("\n"),
                    }
                )
                line += row_span.count("\n")
                previous = end
            passages.append(
                Passage(
                    id=uuid5(claim.revision.id, f"{ordinal}:{fingerprint}"),
                    ordinal=ordinal,
                    content=piece,
                    search_text=search_text,
                    locations=[location, *block.additional_locations],
                    block_ids=[block.id],
                    evidence_kind=block.kind,
                    headings=block.headings,
                    method=block.method,
                    fingerprint=fingerprint,
                )
            )
    if not passages:
        raise IngestionError("NO_EVIDENCE", "The source does not contain searchable evidence.")
    return Manifest(
        workspace_id=claim.event.workspace_id,
        source_version_id=claim.revision.id,
        source_id=claim.event.source_id,
        revision=claim.event.version,
        source_digest=source_digest,
        snapshot_ref=snapshot_ref,
        title=title,
        extractor=extraction.extractor,
        content_type=extraction.content_type,
        mime_type=extraction.mime_type,
        coverage=extraction.coverage,
        warnings=extraction.warnings,
        preprocessing=semantic_version if used_semantic else "recursive-utf8.v1",
        passages=passages,
    )
