"""Offline development migration from Gemini to the pinned E5 retrieval profile.

Stop Desk, Index and Tutor before invoking. Preserves source revisions and their
frozen passage text, locations, extraction snapshots and job state.
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid5

from src.api.lifespan import create_s3
from src.config import Settings
from src.core.storage import Storage
from src.database.pool import database_pool
from src.worker.indexing.chunk import Manifest, Passage, digest, format_passage
from src.worker.indexing.embed import LocalEmbedding
from src.worker.schema import PROFILE
from src.worker.service import MANIFEST_BYTES

OLD_PROFILE = "gemini-embedding-2:768:search:v1"


async def main() -> None:
    settings = Settings()  # pyright: ignore[reportCallIssue]
    encoder = await asyncio.to_thread(LocalEmbedding, settings.embedding_model_path)
    client = await asyncio.to_thread(create_s3, settings)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            storage = Storage(client, settings.s3_bucket, executor)
            async with database_pool(settings) as pool, pool.acquire() as conn, conn.transaction():
                # Prevent a concurrent writer from admitting or publishing a revision.
                await conn.execute(
                    "LOCK TABLE sources, source_versions, ingestion_jobs, ingestion_checkpoints, "
                    "chunks, sessions, transcript_turns IN SHARE ROW EXCLUSIVE MODE"
                )
                if await conn.fetchval("SELECT EXISTS(SELECT 1 FROM transcript_turns)"):
                    raise RuntimeError(
                        "Migration requires preserving existing transcript citations"
                    )
                if await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM ingestion_jobs WHERE status='running')"
                ):
                    raise RuntimeError("Stop and drain ingestion before migrating")
                revisions = await conn.fetch(
                    "SELECT id, workspace_id, source_id, version, status, manifest_ref, snapshot_ref "
                    "FROM source_versions WHERE embedding_profile=$1 ORDER BY id",
                    OLD_PROFILE,
                )
                for revision in revisions:
                    revision_id = revision["id"]
                    old_key = revision["manifest_ref"]
                    chunks = await conn.fetch(
                        "SELECT id, ordinal, content, search_text, input_fingerprint FROM chunks "
                        "WHERE source_version_id=$1 ORDER BY ordinal",
                        revision_id,
                    )
                    if old_key is None:
                        if chunks or revision["status"] == "ready":
                            raise RuntimeError("Missing stored manifest")
                        await conn.execute(
                            "UPDATE source_versions SET embedding_profile=$2 WHERE id=$1",
                            revision_id,
                            PROFILE,
                        )
                        continue
                    scope = f"index/{revision['workspace_id']}/{revision_id}/"
                    manifest = Manifest.model_validate_json(
                        await storage.read_artifact(old_key, scope, MANIFEST_BYTES)
                    )
                    if (
                        manifest.profile != OLD_PROFILE
                        or manifest.source_version_id != revision_id
                        or manifest.workspace_id != revision["workspace_id"]
                        or manifest.source_id != revision["source_id"]
                        or manifest.revision != revision["version"]
                        or manifest.snapshot_ref != revision["snapshot_ref"]
                    ):
                        raise RuntimeError("Stored manifest scope mismatch")
                    if revision["status"] == "ready" and len(chunks) != len(manifest.passages):
                        raise RuntimeError("Ready source has incomplete chunks")
                    by_id = {passage.id: passage for passage in manifest.passages}
                    for chunk in chunks:
                        old = by_id[chunk["id"]]
                        if (
                            old.ordinal != chunk["ordinal"]
                            or old.content != chunk["content"]
                            or old.search_text != chunk["search_text"]
                            or old.fingerprint != chunk["input_fingerprint"]
                        ):
                            raise RuntimeError("Stored chunk differs from manifest")
                    old_ids = [passage.id for passage in manifest.passages]
                    converted: dict[UUID, Passage] = {}
                    for passage in manifest.passages:
                        document = format_passage(manifest.title, passage.search_text)
                        fingerprint = digest(f"{PROFILE}\n{document}".encode())
                        converted[passage.id] = passage.model_copy(
                            update={
                                "fingerprint": fingerprint,
                                "id": uuid5(revision_id, f"{passage.ordinal}:{fingerprint}"),
                            }
                        )
                    migrated = Manifest.model_validate(
                        {
                            **manifest.model_dump(),
                            "profile": PROFILE,
                            "passages": [converted[old_id].model_dump() for old_id in old_ids],
                        }
                    )
                    new_key = await storage.put_artifact(
                        scope + "embedding-e5/manifest", migrated.model_dump_json().encode()
                    )
                    for chunk in chunks:
                        passage = converted[chunk["id"]]
                        vector = await encoder.embed(
                            format_passage(manifest.title, passage.search_text)
                        )
                        await conn.execute(
                            "UPDATE chunks SET id=$2,input_fingerprint=$3,embedding=$4::text::vector "
                            "WHERE id=$1",
                            chunk["id"],
                            passage.id,
                            passage.fingerprint,
                            json.dumps(vector, allow_nan=False),
                        )
                    checkpoints = await conn.fetch(
                        "SELECT c.job_id,c.batch_id,c.accepted_ids,c.fingerprint "
                        "FROM ingestion_checkpoints c JOIN ingestion_jobs j ON j.id=c.job_id "
                        "WHERE j.source_version_id=$1 AND c.stage='indexing' AND c.manifest_id=$2",
                        revision_id,
                        old_key,
                    )
                    for checkpoint in checkpoints:
                        start = int(checkpoint["batch_id"]) - 1
                        old_batch = manifest.passages[start : start + manifest.batch_size]
                        batch = migrated.passages[start : start + manifest.batch_size]
                        if json.loads(checkpoint["accepted_ids"]) != [
                            str(p.id) for p in old_batch
                        ] or checkpoint["fingerprint"] != digest(
                            "".join(p.fingerprint for p in old_batch).encode()
                        ):
                            raise RuntimeError("Checkpoint differs from manifest")
                        await conn.execute(
                            "UPDATE ingestion_checkpoints SET manifest_id=$3,fingerprint=$4,accepted_ids=$5::jsonb "
                            "WHERE job_id=$1 AND stage='indexing' AND batch_id=$2 AND manifest_id=$6",
                            checkpoint["job_id"],
                            checkpoint["batch_id"],
                            new_key,
                            digest("".join(p.fingerprint for p in batch).encode()),
                            json.dumps([str(p.id) for p in batch]),
                            old_key,
                        )
                    await conn.execute(
                        "UPDATE source_versions SET embedding_profile=$2,manifest_ref=$3 WHERE id=$1",
                        revision_id,
                        PROFILE,
                        new_key,
                    )
                    print(f"Prepared revision with {len(chunks)} chunks", flush=True)
                print(f"Migrated {len(revisions)} revisions", flush=True)
    finally:
        client.close()


if __name__ == "__main__":
    asyncio.run(main())
