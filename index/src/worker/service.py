import asyncio
import base64
import hashlib
from collections.abc import Awaitable, Callable

from pydantic import ValidationError

from src.config import Settings
from src.core.storage import Storage
from src.worker.error import IngestionError, LostLease
from src.worker.extraction.checkpoints import PdfCheckpoints
from src.worker.extraction.render import render_snapshot
from src.worker.extraction.router import acquire_youtube, extract, is_youtube_url
from src.worker.extraction.web import SnapshotMetadata, download
from src.worker.extraction.youtube import canonical_url, video_id
from src.worker.indexing.chunk import (
    Manifest,
    SentenceDistances,
    build_manifest,
    digest,
    format_passage,
)
from src.worker.indexing.repository import Publication
from src.worker.repository import Repository, fail_or_retry
from src.worker.schema import PROFILE, Claim

MANIFEST_BYTES = 128 * 1024 * 1024
STANDARD_MANIFEST_BYTES = 32 * 1024 * 1024


class Ingestion:
    def __init__(
        self,
        config: Settings,
        storage: Storage,
        repository: Repository,
        embed: Callable[[str], Awaitable[list[float]]],
        *,
        semantic: SentenceDistances | None = None,
        semantic_version: str = "",
    ) -> None:
        self.config = config
        self.storage = storage
        self.repository = repository
        self.publication = Publication(repository)
        self.embed = embed
        self.semantic = semantic
        self.semantic_version = semantic_version

    async def acquire(self, claim: Claim) -> tuple[bytes, str, str | None, str | None]:
        revision = claim.revision
        limit = self.config.max_input_bytes
        if revision.input_kind == "url":
            youtube = is_youtube_url(revision.original_url)
            identifier = video_id(revision.original_url or "") if youtube else None
            expected_youtube_url = canonical_url(identifier) if identifier else None
            if revision.snapshot_ref:
                snapshot_ref = revision.snapshot_ref
                raw = await self.storage.read_artifact(
                    snapshot_ref, claim.artifact_prefix, limit + 8192
                )
                metadata, separator, content = raw.partition(b"\n")
                if not separator or len(content) > limit:
                    raise IngestionError(
                        "INVALID_SNAPSHOT", "The stored source snapshot is invalid."
                    )
                try:
                    resolved = SnapshotMetadata.model_validate_json(metadata)
                except ValidationError as exc:
                    raise IngestionError(
                        "INVALID_SNAPSHOT", "The stored source snapshot is invalid."
                    ) from exc
            else:
                if not revision.original_url or not (
                    self.config.allow_youtube if youtube else self.config.allow_remote
                ):
                    raise IngestionError(
                        "YOUTUBE_ACCESS_REQUIRED" if youtube else "REMOTE_DISABLED",
                        "Authorized caption access is disabled. Upload a transcript."
                        if youtube
                        else "Remote source acquisition is disabled.",
                    )
                if youtube:
                    resolved, content = await acquire_youtube(
                        revision.original_url, self.config.youtube_languages, limit
                    )
                else:
                    resolved, content = await download(revision.original_url, limit)
                if (
                    self.config.browser_executable
                    and self.config.document_parsers
                    and resolved.mime_type in {"text/html", "application/xhtml+xml"}
                ):
                    content = await render_snapshot(
                        resolved, content, self.config.browser_executable
                    )
                    resolved = resolved.model_copy(update={"mime_type": "text/html"})
                    if len(content) > limit:
                        raise IngestionError(
                            "INPUT_TOO_LARGE", "The rendered source exceeds the worker byte limit."
                        )
                raw = resolved.model_dump_json().encode() + b"\n" + content
                snapshot_ref = await self.storage.put_artifact(claim.artifact_key("snapshot"), raw)
                await self.publication.pin(claim, "snapshot", snapshot_ref, len(raw))
            if expected_youtube_url is not None and resolved.url != expected_youtube_url:
                raise IngestionError(
                    "INVALID_SNAPSHOT", "The transcript snapshot does not match the video."
                )
            return content, resolved.mime_type, resolved.url, snapshot_ref

        if revision.inline_text is not None:
            content = revision.inline_text.encode()
        elif revision.object_key and revision.size_bytes is not None and revision.content_hash:
            if revision.size_bytes > limit:
                raise IngestionError("INPUT_TOO_LARGE", "Input exceeds the worker byte limit.")
            content = await self.storage.read(revision.object_key, limit, revision.object_version)
        else:
            raise IngestionError("UNPINNED_INPUT", "The stored source has no verified input.")
        actual_hash = base64.b64encode(hashlib.sha256(content).digest()).decode()
        if (revision.size_bytes is not None and revision.size_bytes != len(content)) or (
            revision.content_hash is not None and revision.content_hash != actual_hash
        ):
            raise IngestionError(
                "INPUT_MISMATCH", "The input does not match the accepted checksum or size."
            )
        return content, revision.mime_type or "text/plain", None, None

    async def manifest(self, claim: Claim) -> tuple[str, Manifest]:
        revision = claim.revision
        if revision.embedding_profile != PROFILE:
            raise IngestionError(
                "INVALID_PROFILE", "The source has an unsupported embedding profile."
            )
        if key := revision.manifest_ref:
            raw = await self.storage.read_artifact(key, claim.artifact_prefix, MANIFEST_BYTES)
            try:
                manifest = Manifest.model_validate_json(raw)
            except ValidationError as exc:
                raise IngestionError(
                    "INVALID_MANIFEST", "The stored source manifest is invalid."
                ) from exc
            if (
                manifest.profile != PROFILE
                or manifest.workspace_id != claim.event.workspace_id
                or manifest.source_version_id != revision.id
                or manifest.source_id != claim.event.source_id
                or manifest.revision != claim.event.version
                or manifest.snapshot_ref != revision.snapshot_ref
            ):
                raise IngestionError(
                    "MANIFEST_MISMATCH", "The manifest does not match the accepted revision."
                )
            return key, manifest

        await self.repository.stage(claim, "acquisition")
        content, mime, url, snapshot = await self.acquire(claim)
        await self.repository.stage(claim, "extraction")
        pdf_checkpoints = (
            PdfCheckpoints(self.repository, self.storage, claim, content)
            if revision.input_kind != "paste" and b"%PDF-" in content[:1024]
            else None
        )
        extraction = await extract(
            content,
            mime,
            revision.original_filename,
            url,
            paste=revision.input_kind == "paste",
            document_parsers=self.config.document_parsers,
            pdf_models=self.config.pdf_models,
            tessdata=self.config.tessdata,
            legacy_office=self.config.legacy_office,
            speech_model=self.config.speech_model,
            youtube=revision.input_kind == "url" and is_youtube_url(revision.original_url),
            load_pdf_batch=pdf_checkpoints.load if pdf_checkpoints else None,
            save_pdf_batch=pdf_checkpoints.save if pdf_checkpoints else None,
        )
        await self.repository.record_extraction(claim, extraction)
        if extraction.coverage != "complete":
            raise IngestionError(
                "INSUFFICIENT_COVERAGE",
                "Substantive portions of the source could not be extracted.",
            )
        await self.repository.stage(claim, "chunking")
        manifest = await asyncio.to_thread(
            build_manifest,
            claim,
            extraction,
            digest(content),
            snapshot,
            semantic=self.semantic,
            semantic_version=self.semantic_version,
        )
        await self.repository.stage(claim, "enrichment")
        raw = manifest.model_dump_json().encode()
        limit = (
            MANIFEST_BYTES if extraction.mime_type == "application/pdf" else STANDARD_MANIFEST_BYTES
        )
        if len(raw) > limit:
            raise IngestionError("MANIFEST_TOO_LARGE", "Split the source into smaller documents.")
        key = await self.storage.put_artifact(claim.artifact_key("manifest"), raw)
        await self.publication.pin(claim, "manifest", key, len(raw))
        return key, manifest

    async def process(self, claim: Claim) -> str:
        key, manifest = await self.manifest(claim)
        for start in range(0, len(manifest.passages), manifest.batch_size):
            batch = await self.publication.remaining(
                claim, key, manifest.passages[start : start + manifest.batch_size]
            )
            if not batch:
                continue
            await self.repository.stage(claim, "embedding")
            vectors = [
                await self.embed(format_passage(manifest.title, passage.search_text))
                for passage in batch
            ]
            await self.repository.stage(claim, "indexing")
            await self.publication.batch(claim, key, batch, vectors)
        await self.repository.stage(claim, "validation")
        await self.publication.publish(claim, key, manifest)
        return "completed"

    async def execute(self, claim: Claim) -> str:
        async def keep_lease() -> None:
            while True:
                await asyncio.sleep(self.config.lease_seconds / 3)
                await self.repository.renew(claim)

        renewal = asyncio.create_task(keep_lease())
        work = asyncio.create_task(self.process(claim))
        try:
            completed, _ = await asyncio.wait((renewal, work), return_when=asyncio.FIRST_COMPLETED)
            if work in completed:
                return await work
            await renewal
            raise RuntimeError("Lease renewal stopped unexpectedly")
        except IngestionError as exc:
            async with self.repository.fenced(claim) as (connection, rows):
                return await fail_or_retry(connection, claim, rows, exc)
        finally:
            for task in (work, renewal):
                if not task.done():
                    task.cancel()
            await asyncio.gather(work, renewal, return_exceptions=True)


async def disposition(ingestion: Ingestion, claim: Claim) -> str:
    try:
        return await ingestion.execute(claim)
    except LostLease:
        # A committed result/cancellation or the expired-lease sweep owns recovery.
        return "lease_lost"
