from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PDF_MAX_PAGES = 1000
PDF_BATCH_PAGES = 32
PDF_BATCH_CONVERSION_SECONDS = 240
PDF_BATCH_CPU_SECONDS = 300
PDF_BATCH_TIMEOUT_SECONDS = 300
MAX_PDF_BLOCKS = 32768

ContentType = Literal["text", "website", "document", "image", "audio", "video"]


class Region(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    left: float
    top: float
    right: float
    bottom: float
    units: Literal["pixels", "points"]

    @model_validator(mode="after")
    def validate_bounds(self) -> "Region":
        if not (0 <= self.left < self.right and 0 <= self.top < self.bottom):
            raise ValueError("invalid source region")
        return self


class Location(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)
    section: str | None = None
    url: str | None = None
    page: int | None = None
    slide: int | None = None
    element: int | None = None
    region: Region | None = None
    start_seconds: float | None = Field(default=None, ge=0)
    end_seconds: float | None = Field(default=None, gt=0)
    language: str | None = None
    video_id: str | None = None
    caption_type: Literal["manual", "auto-generated"] | None = None
    provider: str | None = None

    @model_validator(mode="after")
    def validate_lines(self) -> "Location":
        if (self.line_start is None) != (self.line_end is None) or (
            self.line_start is not None
            and self.line_end is not None
            and self.line_start > self.line_end
        ):
            raise ValueError("invalid source line range")
        if (self.start_seconds is None) != (self.end_seconds is None) or (
            self.start_seconds is not None
            and self.end_seconds is not None
            and self.start_seconds >= self.end_seconds
        ):
            raise ValueError("invalid media time range")
        return self


class Block(BaseModel):
    id: str
    kind: Literal["heading", "paragraph", "code", "list", "table"]
    text: str = Field(min_length=1)
    location: Location
    headings: tuple[str, ...] = ()
    method: Literal["native", "ocr", "mixed", "transcription", "caption"] = "native"
    additional_locations: tuple[Location, ...] = ()
    repeat_header_rows: Literal[0, 1, 2] = 0

    @field_validator("text")
    @classmethod
    def validate_text(cls, text: str) -> str:
        if not text.strip() or "\0" in text:
            raise ValueError("empty or invalid evidence text")
        text.encode()
        return text


class Extraction(BaseModel):
    schema_version: Literal["extraction.v1"] = "extraction.v1"
    extractor: str
    content_type: ContentType
    mime_type: str
    blocks: list[Block] = Field(min_length=1, max_length=MAX_PDF_BLOCKS)
    coverage: Literal["complete", "partial"] = "complete"
    warnings: list[str] = Field(default_factory=list)
    ocr_units: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_block_count(self) -> "Extraction":
        if self.mime_type != "application/pdf" and len(self.blocks) > 4096:
            raise ValueError("too many extracted blocks")
        return self


class PdfBatch(Extraction):
    # Entirely blank but verified page ranges are valid batches.
    blocks: list[Block] = Field(max_length=4096)
    first_page: int = Field(ge=1, le=PDF_MAX_PAGES)
    last_page: int = Field(ge=1, le=PDF_MAX_PAGES)

    @model_validator(mode="after")
    def validate_pages(self) -> "PdfBatch":
        if not 0 <= self.last_page - self.first_page < PDF_BATCH_PAGES:
            raise ValueError("invalid PDF page range")
        if self.mime_type != "application/pdf" or self.content_type != "document":
            raise ValueError("invalid PDF batch type")
        if self.ocr_units > self.last_page - self.first_page + 1:
            raise ValueError("invalid OCR page count")
        if len({block.id for block in self.blocks}) != len(self.blocks):
            raise ValueError("duplicate PDF evidence IDs")
        for block in self.blocks:
            for location in (block.location, *block.additional_locations):
                if location.page is None or not self.first_page <= location.page <= self.last_page:
                    raise ValueError("PDF evidence outside requested page range")
        return self
