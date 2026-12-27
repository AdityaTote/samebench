import json
from collections.abc import Sequence
from typing import TYPE_CHECKING
from uuid import UUID

from asyncpg import Record

from src.worker.error import IngestionError
from src.worker.indexing.chunk import Manifest, Passage, digest
from src.worker.indexing.embed import validate_vector
from src.worker.repository import Repository, enqueue
from src.worker.schema import PROFILE, Claim

if TYPE_CHECKING:
    from asyncpg.pool import PoolConnectionProxy


def locations(passage: Passage) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for location in passage.locations:
        data = location.model_dump(exclude_none=True)
        if (
            location.video_id
            and location.start_seconds is not None
            and location.end_seconds is not None
        ):
            data["start_ms"] = round(location.start_seconds * 1000)
            data["end_ms"] = max(
                round(location.end_seconds * 1000), round(location.start_seconds * 1000) + 1
            )
        result.append(data)
    return result


def metadata(passage: Passage) -> dict[str, object]:
    return {
        "blocks": passage.block_ids,
        "kind": passage.evidence_kind,
        "headings": list(passage.headings),
        "method": passage.method,
    }


def matches(rows: Sequence[Record], passages: Sequence[Passage]) -> bool:
    return len(rows) == len(passages) and all(
        row["id"] == passage.id
        and row["ordinal"] == passage.ordinal
        and row["input_fingerprint"] == passage.fingerprint
        and row["content"] == passage.content
        and row["search_text"] == passage.search_text
        and json.loads(row["locations"]) == locations(passage)
        and json.loads(row["metadata"]) == metadata(passage)
        and row["valid_vector"]
        for row, passage in zip(rows, passages, strict=True)
    )


async def staged(
    connection: "PoolConnectionProxy", claim: Claim, ids: list[UUID] | None
) -> list[Record]:
    return await connection.fetch(
        """SELECT id, ordinal, input_fingerprint, content, search_text, locations, metadata,
                  vector_norm(embedding) > 0 AND vector_dims(embedding) = 768 AS valid_vector
           FROM chunks WHERE workspace_id=$1 AND source_version_id=$2
             AND ($3::uuid[] IS NULL OR id=ANY($3::uuid[])) ORDER BY ordinal""",
        claim.event.workspace_id,
        claim.revision.id,
        ids,
    )


class Publication:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository

    async def pin(self, claim: Claim, column: str, key: str, size: int) -> None:
        statements = {
            "snapshot": "UPDATE source_versions SET snapshot_ref=$2 WHERE id=$1 AND snapshot_ref IS NULL",
            "manifest": "UPDATE source_versions SET manifest_ref=$2 WHERE id=$1 AND manifest_ref IS NULL",
        }
        async with self.repository.fenced(claim) as (connection, _):
            result = await connection.execute(statements[column], claim.revision.id, key)
            if result != "UPDATE 1":
                raise IngestionError(
                    "ARTIFACT_CONFLICT", "A conflicting source artifact was already accepted."
                )
            await connection.execute(
                """INSERT INTO usage_events
                   (user_id,workspace_id,source_version_id,deduplication_key,usage_type,quantity,unit)
                   VALUES ($1,$2,$3,$4,'storage',$5,'bytes') ON CONFLICT (deduplication_key) DO NOTHING""",
                claim.user_id,
                claim.event.workspace_id,
                claim.revision.id,
                key,
                size,
            )

    async def remaining(
        self, claim: Claim, manifest_ref: str, batch: list[Passage]
    ) -> list[Passage]:
        async with self.repository.fenced(claim) as (connection, rows):
            if rows.revision["manifest_ref"] != manifest_ref:
                raise IngestionError("MANIFEST_MISMATCH", "The source manifest changed.")
            checkpoint = await connection.fetchrow(
                """SELECT fingerprint, accepted_ids FROM ingestion_checkpoints
                   WHERE job_id=$1 AND stage='indexing' AND manifest_id=$2 AND batch_id=$3""",
                claim.event.job_id,
                manifest_ref,
                str(batch[0].ordinal),
            )
            if checkpoint is None:
                return batch
            ids = [passage.id for passage in batch]
            if (
                checkpoint["fingerprint"] != digest("".join(p.fingerprint for p in batch).encode())
                or json.loads(checkpoint["accepted_ids"]) != [str(value) for value in ids]
                or not matches(await staged(connection, claim, ids), batch)
            ):
                raise IngestionError(
                    "CHECKPOINT_MISMATCH", "Staged passages do not match the accepted batch."
                )
            return []

    async def batch(
        self, claim: Claim, manifest_ref: str, batch: list[Passage], vectors: list[list[float]]
    ) -> None:
        if len(batch) != len(vectors):
            raise IngestionError(
                "INVALID_VECTOR", "Embedding count does not match the passage count."
            )
        async with self.repository.fenced(claim) as (connection, rows):
            if (
                rows.revision["manifest_ref"] != manifest_ref
                or rows.revision["embedding_profile"] != PROFILE
            ):
                raise IngestionError("MANIFEST_MISMATCH", "The source manifest or profile changed.")
            await connection.executemany(
                """INSERT INTO chunks
                   (id,workspace_id,source_version_id,ordinal,content,search_text,
                    locations,metadata,input_fingerprint,embedding)
                   VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8::jsonb,$9,$10::text::vector)""",
                [
                    (
                        passage.id,
                        claim.event.workspace_id,
                        claim.revision.id,
                        passage.ordinal,
                        passage.content,
                        passage.search_text,
                        json.dumps(locations(passage)),
                        json.dumps(metadata(passage)),
                        passage.fingerprint,
                        json.dumps(validate_vector(vector), allow_nan=False),
                    )
                    for passage, vector in zip(batch, vectors, strict=True)
                ],
            )
            await connection.execute(
                """INSERT INTO ingestion_checkpoints
                   (job_id,stage,manifest_id,batch_id,fingerprint,accepted_ids)
                   VALUES ($1,'indexing',$2,$3,$4,$5::jsonb)""",
                claim.event.job_id,
                manifest_ref,
                str(batch[0].ordinal),
                digest("".join(p.fingerprint for p in batch).encode()),
                json.dumps([str(p.id) for p in batch]),
            )

    async def publish(self, claim: Claim, manifest_ref: str, manifest: Manifest) -> None:
        async with self.repository.fenced(claim) as (connection, rows):
            if (
                rows.revision["manifest_ref"] != manifest_ref
                or rows.revision["embedding_profile"] != manifest.profile
                or manifest.coverage != "complete"
                or not matches(await staged(connection, claim, None), manifest.passages)
            ):
                raise IngestionError(
                    "PUBLICATION_INCOMPLETE",
                    "The complete searchable source could not be verified.",
                )
            event = claim.event
            await connection.execute(
                """UPDATE source_versions SET status='retired'
                   WHERE workspace_id=$1 AND source_id=$2 AND version=$3 AND status='ready'""",
                event.workspace_id,
                event.source_id,
                rows.source["active_version"],
            )
            await connection.execute(
                """UPDATE source_versions SET status='ready', ready_at=now(), content_type=$2,
                   mime_type=$3, coverage=$4::jsonb WHERE id=$1""",
                claim.revision.id,
                manifest.content_type,
                manifest.mime_type,
                json.dumps({"status": manifest.coverage, "warnings": manifest.warnings}),
            )
            await connection.execute(
                "UPDATE sources SET active_version=$2, updated_at=now() WHERE id=$1",
                event.source_id,
                event.version,
            )
            await connection.execute(
                """UPDATE ingestion_jobs SET status='completed', stage='publication',
                   lease_owner=NULL, lease_until=NULL, error_code=NULL, error_message=NULL,
                   completed_at=now(), updated_at=now() WHERE id=$1""",
                event.job_id,
            )
            await enqueue(
                connection,
                event,
                claim.correlation,
                chunks=len(manifest.passages),
                coverage=manifest.coverage,
            )
