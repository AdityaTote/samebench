from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PositiveInt

PROFILE = "gemini-embedding-2:768:search:v1"
ROUTE = "source.ingestion.v1"
QUEUE = "ingest.work.v1"
WORK = "samebench.work"
EVENTS = "samebench.events"


class IngestionEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["source.ingestion.v1"]
    event_id: UUID
    job_id: UUID
    workspace_id: UUID
    source_id: UUID
    version: Annotated[PositiveInt, Field(strict=True, le=2147483647)]
    attempt: Annotated[PositiveInt, Field(strict=True, le=2147483647)]
    occurred_at: AwareDatetime
    trace_id: str = Field(min_length=1, max_length=128)


class Revision(BaseModel):
    id: UUID
    input_kind: Literal["upload", "paste", "url"]
    inline_text: str | None
    original_url: str | None
    original_filename: str | None
    object_key: str | None
    object_version: str | None
    content_hash: str | None
    size_bytes: int | None
    mime_type: str | None
    snapshot_ref: str | None
    manifest_ref: str | None
    embedding_profile: str


@dataclass(frozen=True)
class Claim:
    event: IngestionEvent
    correlation: UUID
    user_id: UUID
    title: str
    revision: Revision
    owner: str
    generation: int

    @property
    def artifact_prefix(self) -> str:
        return f"index/{self.event.workspace_id}/{self.revision.id}/"

    def artifact_key(self, name: str) -> str:
        return f"{self.artifact_prefix}{self.generation}/{name}"
