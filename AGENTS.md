# Samebench

Samebench is a voice-first learning platform. Learners bring their own sources, join a live lesson and receive a study report and updated teaching memory afterward.

## Start here

- Read the closest applicable `AGENTS.md` and the relevant contract before making changes. When starting from the repository root, explicitly read the service-level instructions for every affected service. Paths below describe the agreed target; verify the actual checkout.
- For Go or Python backend work, read `.agents/skills/backend-engineering/SKILL.md`. If it is not installed, use `skills/backend-engineering/SKILL.md` when present. For Next.js/TypeScript work, read `.agents/skills/frontend-engineering/SKILL.md`. Follow each skill's relevant references. Keep skills portable: project-specific rules belong here and in service instructions.
- Read `docs/architecture.md` for system architecture, `docs/architecture/folder-structure.md` for code placement, `docs/contracts.md` for handoffs, `docs/database/README.md` and `docs/database/schema.sql` for database ownership and definitions, and `docs/decisions.md` for agreed decisions and unresolved rollout questions. Read only the service contracts relevant to the change. If a needed document is missing, surface that gap rather than inventing decisions.
- Treat this file and the agreed contracts as the design. Compare actual code, migrations, configuration and callers with them. Where behavior conflicts, identify the concrete difference before changing the decision. Keep exact schema, routes and payloads in their owning contracts.

## Choose the owner

| Work | Service | Invariant |
| --- | --- | --- |
| Accounts, plans, workspaces, sources, session admission, reports and learner-facing HTTP | Desk · Go · `desk/` | Scope every operation to the authenticated account. One workspace can have multiple sources and sessions. |
| File, URL, YouTube, image and audio extraction, chunking, embedding, publication | Index (Indexer) · Python · `index/` | One current authorized source revision supplies searchable chunks with origin metadata. |
| Signaling, speech, retrieval, interruption, confirmed dialogue and connected time | Tutor · Python · `tutor/` | One isolated pipeline per call. A reconnect preserves the same session and budget. |
| Transcript archive, study report, learning state | Recall · Python · `recall/` | Each output can complete and recover independently after finalization. |
| Learner interface and browser session/media lifecycle | Next.js/TypeScript client · use actual web directory | Consume Desk and Tutor contracts without duplicating backend authorization, admission or billing rules. |

All four backend services share PostgreSQL and pgvector. Enforce field and operation ownership in application code for V1 and keep one shared migration history. Discuss schema changes first. Use RabbitMQ for durable work and private S3 for source objects and archives. Do not introduce a new service or provider without an agreed reason.

## Cross-service workflows

### Source to search

Desk reserves an upload, verifies the completed object and pins its revision. Commit the job and outbox event before reporting acceptance. Index routes each source to the suitable extractor, normalizes, cleans, chunks, embeds, validates and publishes. Preserve source, revision, section and available page or timestamp metadata. Prefer semantic chunking with recursive fallback. Publish only for the current authorized revision; a failed replacement must leave the previous active revision usable. Index document and Tutor query embeddings share the profile defined in the contracts. Test duplicate completion, stale results and retrieval by another account.

### Join to hangup

Create sessions on explicit Join. Check account/workspace ownership, plan and budget, a searchable source and the account's active slot. Retrying the same admission preserves the session and budget. Desk issues the access grant; the browser connects directly to Tutor over the agreed signaling and WebRTC contracts. Desk does not relay voice media.

Tutor uses the agreed Pipecat pipeline and custom processors, streaming WebSockets for speech and SSE for streamed model responses where supported. Teach from authorized sources, adapt to learner goals and check understanding. Retain provenance and speak citations on request. Discard stale output after interruption; a temporary disconnect preserves the session. On final closure settle duration, seal confirmed dialogue and record the completion event together. Drain active calls with a deadline during deployment.

### Call to memory

Recall consumes a finalized eligible session. Verify the archive before recording its location and retain original turns in PostgreSQL for V1. Generate the study report and learning analysis independently. Preserve learner-edited titles. Keep teaching memory as Markdown, private observations out of learner reports, and newer memory safe from older retries. A failed archive or analysis must not hide an available report.

## Operations and recovery

- Prefer typed events with job references and revisions; propagate a durable correlation ID. Keep distinct event formats distinct and machine-readable errors consistent.
- Commit durable changes and outbox records together, confirm routing and broker publication, and acknowledge only after a durable disposition. Verify current state, access, revision and lease before publishing worker results or replaying. Record exhausted failures in PostgreSQL with safe reason, attempts, timestamps and replay references. V1 uses no dead-letter queue.
- Keep Desk liveness and readiness separate. Authenticate worker operations endpoints for health, readiness and metrics. Never log raw transcripts, private prompts, credentials or signed URLs.
- Use isolated Compose dependencies for development. For cross-service changes, verify the handoff, downstream result and a recovery case. Label any boundary exercised only with a fixture.

## Implementation workflow

1. Identify the requested behavior, owning module and relevant contracts, callers and existing conventions. For bugs, locate the first observable divergence. Inspect the current Git status and diff when available; preserve unrelated edits.
2. Plan complex or cross-service work. Raise conflicts, unapproved schema/contract/business-rule changes, provider changes or architecture replacements before implementation. Proceed with independent scoped work while a decision is pending.
3. Implement the complete production path with validated inputs, explicit error handling, cancellation, resource cleanup and appropriate tests. Keep generated code generated. Do not introduce bypasses, pretend integrations, dead layers or unnecessary dependencies.
4. Respect existing manifests, lockfiles and configured scripts. Run relevant checks from their owning module; do not guess frontend scripts or tool availability. Verify success, the most consequential failure and preserved invariants. For multi-service changes check the actual producer and consumer contracts.
5. Review the final diff, include affected contract/config changes when necessary, and report actual tests, results, material choices and unverified boundaries. Do not commit, push, rewrite history, run destructive commands or touch production resources without explicit authorization.

Keep credentials, personal model preferences and provider authentication outside committed agent configurations. Do not expose secrets or private learner data. Preserve the user's existing creative and engineering workflow.
