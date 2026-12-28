"""Typed schema for learner-facing study report synthesis."""

from __future__ import annotations

import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ESCAPED_NEWLINE_BLOCK_RE = re.compile(r"(?:\\r)?\\n(?:(?:\\r)?\\n|#{1,6}\s|[-*+]\s|\d+\.\s|>\s)")
_ESCAPED_NEWLINE_RE = re.compile(r"(?<!\\)(?:\\r)?\\n")


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="ignore")

    source_id: UUID
    version: int = Field(ge=1)
    page: int | None = Field(default=None, ge=1)
    section: str | None = Field(default=None, max_length=200)
    timestamp_ms: int | None = Field(default=None, ge=0)

    def to_json_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "source_id": str(self.source_id),
            "version": self.version,
        }
        if self.page is not None:
            out["page"] = self.page
        if self.section is not None and self.section.strip():
            out["section"] = self.section.strip()
        if self.timestamp_ms is not None:
            out["timestamp_ms"] = self.timestamp_ms
        return out


class StudyReportOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=320)
    summary: str = Field(min_length=1, max_length=2000)
    key_points: list[str] = Field(default_factory=list, max_length=20)
    detailed_notes_md: str | None = Field(default=None, max_length=16000)
    unresolved_questions: list[str] = Field(default_factory=list, max_length=15)
    revision_topics: list[str] = Field(default_factory=list, max_length=15)
    next_topics: list[str] = Field(default_factory=list, max_length=15)
    source_references: list[SourceReference] = Field(default_factory=list, max_length=50)

    @field_validator("key_points", "unresolved_questions", "revision_topics", "next_topics")
    @classmethod
    def _clean_items(cls, items: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in items:
            text = " ".join(item.split()).strip()
            if not text:
                continue
            key = text.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(text[:400])
        return cleaned

    @field_validator("title", "summary")
    @classmethod
    def _trim_required(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Field must not be blank")
        return trimmed

    @field_validator("detailed_notes_md")
    @classmethod
    def _normalize_escaped_newlines(cls, value: str | None) -> str | None:
        if value is None or "\n" in value or "\\n" not in value:
            return value
        # Models occasionally double-escape Markdown newlines in JSON strings.
        # Only unescape when there are no real newlines and Markdown block structure is visible.
        if _ESCAPED_NEWLINE_BLOCK_RE.search(value):
            return _ESCAPED_NEWLINE_RE.sub("\n", value)
        return value
