"""Typed schema for evidence-checked learning analysis."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EvidenceObservation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    statement: str = Field(min_length=1, max_length=320)
    evidence_turns: list[int] = Field(min_length=1, max_length=10)

    @field_validator("statement")
    @classmethod
    def _clean_statement(cls, value: str) -> str:
        collapsed = " ".join(value.split()).strip()
        if not collapsed:
            raise ValueError("Observation statement must not be blank")
        return collapsed

    @field_validator("evidence_turns")
    @classmethod
    def _clean_turns(cls, values: list[int]) -> list[int]:
        deduped = sorted({v for v in values if v > 0})
        if not deduped:
            raise ValueError("At least one positive evidence turn is required")
        return deduped


class LearningAnalysisOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    topic: str = Field(default="Session notes", min_length=1, max_length=120)
    demonstrated: list[EvidenceObservation] = Field(default_factory=list, max_length=15)
    open_questions: list[EvidenceObservation] = Field(default_factory=list, max_length=15)
    corrected_misconceptions: list[EvidenceObservation] = Field(default_factory=list, max_length=15)
    teaching_observations: list[EvidenceObservation] = Field(default_factory=list, max_length=15)
    profile_preferences: list[EvidenceObservation] = Field(default_factory=list, max_length=5)

    @field_validator("topic")
    @classmethod
    def _clean_topic(cls, value: str) -> str:
        return " ".join(value.split()).strip() or "Session notes"
