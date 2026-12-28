"""Durable, revision-scoped PDF extraction batches."""

import json

from pydantic import ValidationError

from src.core.storage import Storage
from src.worker.error import IngestionError
from src.worker.extraction.router import MAX_PARSER_OUTPUT
from src.worker.extraction.schema import PdfBatch
from src.worker.indexing.chunk import digest
from src.worker.repository import Repository
from src.worker.schema import Claim


class PdfCheckpoints:
    def __init__(self, repository: Repository, storage: Storage, claim: Claim, content: bytes):
        self.repository = repository
        self.storage = storage
        self.claim = claim
        # Includes the extraction implementation and exact immutable input.
        self.manifest_id = f"pdf-docling-2.159.2-tesseract-batches.v1:{digest(content)}"

    def identity(self, first: int, last: int) -> tuple[str, str]:
        batch_id = f"{first}-{last}"
        return batch_id, digest(f"{self.manifest_id}:{batch_id}".encode())

    async def load(self, first: int, last: int) -> PdfBatch | None:
        batch_id, fingerprint = self.identity(first, last)
        async with self.repository.fenced(self.claim) as (connection, _):
            row = await connection.fetchrow(
                """SELECT artifact_key,fingerprint,accepted_ids FROM ingestion_checkpoints
                   WHERE job_id=$1 AND stage='extraction' AND manifest_id=$2 AND batch_id=$3""",
                self.claim.event.job_id,
                self.manifest_id,
                batch_id,
            )
        if row is None:
            return None
        key = row["artifact_key"]
        if not key or row["fingerprint"] != fingerprint:
            raise IngestionError("CHECKPOINT_MISMATCH", "The PDF batch checkpoint is invalid.")
        raw = await self.storage.read_artifact(key, self.claim.artifact_prefix, MAX_PARSER_OUTPUT)
        try:
            batch = PdfBatch.model_validate_json(raw)
        except ValidationError as exc:
            raise IngestionError("CHECKPOINT_MISMATCH", "The stored PDF batch is invalid.") from exc
        if (
            (batch.first_page, batch.last_page) != (first, last)
            or batch.coverage != "complete"
            or json.loads(row["accepted_ids"]) != [block.id for block in batch.blocks]
        ):
            raise IngestionError("CHECKPOINT_MISMATCH", "The stored PDF evidence changed.")
        return batch

    async def save(self, batch: PdfBatch) -> None:
        batch_id, fingerprint = self.identity(batch.first_page, batch.last_page)
        if batch.coverage != "complete":
            raise IngestionError("INSUFFICIENT_COVERAGE", "A partial PDF batch cannot be accepted.")
        raw = batch.model_dump_json().encode()
        if len(raw) > MAX_PARSER_OUTPUT:
            raise IngestionError(
                "EXTRACTOR_OUTPUT_LIMIT", "The PDF batch exceeds the evidence limit."
            )
        key = await self.storage.put_artifact(self.claim.artifact_key(f"pdf-{batch_id}"), raw)
        async with self.repository.fenced(self.claim) as (connection, _):
            await connection.execute(
                """INSERT INTO ingestion_checkpoints
                   (job_id,stage,manifest_id,batch_id,artifact_key,fingerprint,accepted_ids)
                   VALUES ($1,'extraction',$2,$3,$4,$5,$6::jsonb)""",
                self.claim.event.job_id,
                self.manifest_id,
                batch_id,
                key,
                fingerprint,
                json.dumps([block.id for block in batch.blocks]),
            )
            await connection.execute(
                """INSERT INTO usage_events
                   (user_id,workspace_id,source_version_id,deduplication_key,usage_type,quantity,unit)
                   VALUES ($1,$2,$3,$4,'storage',$5,'bytes') ON CONFLICT (deduplication_key) DO NOTHING""",
                self.claim.user_id,
                self.claim.event.workspace_id,
                self.claim.revision.id,
                key,
                len(raw),
            )
