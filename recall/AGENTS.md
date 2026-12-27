# Recall · Python

Follow root `AGENTS.md` and the shared backend-engineering skill. Recall owns independently recoverable post-call jobs, private transcript archives, learner-facing reports and teaching memory. Tutor owns confirmed dialogue and finalized duration; Desk serves learner-facing results.

## Read before implementation

- `docs/samebench-recall/architecture.md`, `api.md`, `outputs.md`, `memory.md` and `database.md` under `docs/samebench-recall/`.
- `docs/contracts.md`, `docs/worker-operations.md`, `docs/database/04-worker-reliability.md` and the relevant session, transcript, job, artifact and memory table contracts.
- `docs/architecture/folder-structure.md` for placement and worker lifecycle.

## Implementation

- Use one FastAPI lifespan and bounded completion/task consumers. Verify session ownership, sealed/ended state and confirmed dialogue before scheduling. Skip ineligible empty/failed calls; surface unresolved sealed turns for repair according to the contract.
- Schedule one missing job per eligible task type and its outbox dispatch in one transaction. Resolve current access and attempt from durable state when claiming a delivery. Recheck lease generation and expiry when committing each result. Keep retries, recovery and ACK behavior aligned with shared worker rules.
- Keep archive, synthesis and learning analysis as independent task handlers. Both model tasks can read finalized PostgreSQL turns before the archive exists. Avoid a serial dependency that makes the report unavailable whenever an unrelated task fails.
- Verify the private archive before committing its metadata; retain original turns for V1. Make report writes learner-facing and preserve explicitly edited titles. Keep private learning observations out of reports. Store teaching memory as Markdown and preserve explicit preferences over inferred notes.
- Load latest memory and protect it against older job results. Validate model outputs and evidence before writing, distinguish incomplete coverage, and prevent duplicate or stale effects. Do not invent memory from an empty call. Preserve a completed report during archive or analysis failure.
- Bound storage and model requests separately, release database connections during external calls, track provider usage independently of learner connected time, and keep operations endpoints authenticated. Do not log transcripts, memory or private prompts.

## Verify

Use the service's configured Python checks and tests. Test duplicate completion scheduling, stale task leases, ineligible calls, isolated report success during archive/analysis failure, archive verification failure, edited titles and older analysis versus newer memory. Verify retries and partial results with an isolated database/broker when available. Report fixture-only model and S3 boundaries and preserve finished outputs during recovery.
