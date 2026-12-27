# Samebench database

[Engineering guide](../README.md) / Shared PostgreSQL and pgvector

The [master schema](schema.sql) defines **24 tables, 259 columns, two read views, one plan enforcement function and its trigger**. The Trial seed provides 1,200 connected seconds across all workspaces. Use the SQL on a fresh database with pgvector available. Existing deployments need a migration.

| Question | Start here |
| --- | --- |
| What does each column mean? | [Table directory and per-table field dictionaries](01-table-map.md) |
| Which service reads or writes a record? | [Desk](../samebench-desk/database.md) · [Tutor](../samebench-tutor/database.md) · [Index](../samebench-index/database.md) · [Recall](../samebench-recall/database.md) |
| What counts as connected time? | [Call lifecycle and plan trigger](02-call-lifecycle.md) |
| When is a revision usable? | [Source lifecycle](03-source-lifecycle.md), [source catalog](views/source_catalog.md) and [visible chunks](views/visible_chunks.md) |
| What protects against duplicate jobs and concurrent updates? | [Worker reliability](04-worker-reliability.md) |
| How do I test a new schema? | [Verification checklist](05-verification.md) |

## Relationships

Read each line from parent to child. These views show the principal ownership paths. Consult the SQL for the exact composite keys and reverse pointers.

### Accounts and lessons

```mermaid
erDiagram
    users ||--o| auth_identities : links
    users ||--o{ auth_sessions : opens
    users ||--o{ oauth_transactions : links
    auth_sessions ||--o{ oauth_transactions : binds
    users ||--o{ idempotency_keys : retries
    users ||--o| user_profiles : configures
    users ||--o| user_entitlements : receives
    plans ||--o{ user_entitlements : governs
    users ||--o{ workspaces : owns
    workspaces ||--o| workspace_memory : retains
    workspaces ||--o{ sessions : contains
    sessions ||--o| session_memory : checkpoints
```

A device login is independent of a lesson. The optional entitlement pointer identifies one current call belonging to the same account. The profile stores general memory in `memory_md`. Workspace notes and learning state share a revision. Session state uses `state_md` and a numeric replay position. See [memory rules](../samebench-recall/memory.md).

### Resources and publication

```mermaid
erDiagram
    workspaces ||--o{ sources : contains
    sources ||--|{ source_versions : versions
    source_versions ||--o| ingestion_jobs : schedules
    ingestion_jobs ||--o{ ingestion_checkpoints : checkpoints
    source_versions ||--o{ chunks : provides
```

Every committed source has a target version. A pending upload can exist without a job. The active and target pointers must refer to revisions within that source and workspace. The deferred target key lets Desk insert both rows in one transaction.

### Conversation results and usage

```mermaid
erDiagram
    sessions ||--o{ transcript_turns : records
    sessions ||--o| transcripts : archives
    sessions ||--o{ post_call_jobs : schedules
    sessions ||--o| session_artifacts : summarizes
    users ||--o{ usage_events : incurs
    sessions o|--o{ usage_events : attributes
    source_versions o|--o{ usage_events : attributes
```

A session can have one job per task type. A usage event requires an account. A reference to a session or source revision also requires a workspace. [Outbox events](tables/outbox_events.md) stand apart because their aggregate depends on the event. Consumers resolve it through the [message contract](../contracts.md).

## Storage boundaries

[Worker failures](tables/worker_failures.md) record unassignable deliveries separately. Valid failed jobs retain their own recovery data. Correlation IDs connect dispatches across services.

PostgreSQL holds small UTF-8 pastes, durable state, passages, vectors, search terms and private object references. S3 stores original bytes, snapshots, manifests and verified JSON archives. RabbitMQ transports identifiers. Access checks belong to the services. Views filter publication state but cannot infer caller identity. Preserve historical references and apply explicit cleanup policies to soft-deleted records.
