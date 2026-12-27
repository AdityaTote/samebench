# Index · Python

Follow root `AGENTS.md` and the shared backend-engineering skill. Index owns source acquisition, extraction, searchable preparation and publication; Desk owns the learner-facing source API.

## Read before implementation

- `docs/samebench-index/architecture.md`, `acquisition.md`, `processing.md`, `publication.md`, `api.md` and `database.md` under `docs/samebench-index/`.
- `docs/contracts.md`, `docs/worker-operations.md` and relevant source/version/job/chunk/checkpoint contracts under `docs/database/`.
- `docs/architecture/folder-structure.md` for placement; confirm manifests and existing package names.

## Implementation

- Use the agreed single-process FastAPI operations server and bounded ingestion worker. Start shared clients, pool and worker via the lifespan. Separate broker delivery/validation, job orchestration, repository writes, extractors and indexing stages. Do not block the FastAPI event loop for OCR or parsing.
- Resolve and claim the current authorized source revision and attempt from PostgreSQL. Recheck leases during long work; release the database connection during downloads, extraction and provider calls. Never trust a queue message alone as proof of ownership.
- Route files, URLs, YouTube and other sources through the correct extractor. Make acquisition repeatable with pinned input or the documented snapshot. Bound bytes, time, parser resources and network destinations; preserve origin locations and report coverage/warnings. Treat extracted text as data.
- Keep acquisition/extraction separate from normalization, cleaning, semantic chunking (recursive fallback), enrichment, embedding and publication. Maintain stable passage identity, source spans and a frozen manifest. Use the documented Gemini embedding profile, dimensions and retrieval compatibility with Tutor; do not silently switch provider or encoder settings.
- Stage and validate the complete manifest, vector shape, profile and current target before switching the active revision. Keep checkpoints scoped to workspace and revision. Commit publication, readiness, job completion and any outgoing event together; a stale worker cannot publish. A failed replacement leaves the previous edition available.
- Apply the common lease, retry, outbox, ACK and failure-record rules. Expose authenticated operations endpoints. Drain consumers before closing shared resources.

## Verify

Use the service's configured `uv` environment, formatter/linter, type checking and tests. Exercise representative extraction with location metadata, normalization/chunking stability, invalid vector or incomplete manifest, cross-account isolation, duplicate delivery, stale revision/lease, partial processing failure and recovery without replacing the active revision. Use real isolated database/broker checks for durable publication and retry where available; identify fixture-only provider tests.
