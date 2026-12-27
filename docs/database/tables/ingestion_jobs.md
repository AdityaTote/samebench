# `ingestion_jobs`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Source ingestion and search

**One row represents** one logical job per accepted source version.

This row coordinates retries and helps the UI distinguish extraction progress from search readiness. One accepted revision has at most one job even when RabbitMQ delivers the request twice.

- **Writers**  Desk enqueues. Index and recovery process advance the job.
- **Readers**  Desk progress endpoint, Index and recovery process.
- **References**  [`source_versions`](source_versions.md)
- **Referenced by**  [`ingestion_checkpoints`](ingestion_checkpoints.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Stable job ID also used for request correlation. |
| `workspace_id` | `uuid` | No | — | Must match the referenced version. Validate it against the trusted request before work. |
| `source_version_id` | `uuid` | No | — | Unique input revision for this job. A new version can have its own job. |
| `stage` | `text` | No | `'acquisition'` | Current unit of pipeline progress. The default is `acquisition`. See the ordered stage list in the source guide. |
| `status` | `text` | No | `'queued'` | Execution state. Allowed values are `queued`, `running`, `retry_wait`, `completed`, `failed` and `cancelled`. |
| `attempt` | `integer` | No | `1` | Current scheduled attempt, starting at 1. A duplicate transport delivery keeps the same attempt. |
| `max_attempts` | `integer` | No | `4` | Upper bound including the initial attempt. The database default of 4 permits up to three scheduled retries. |
| `next_attempt_at` | `timestamptz` | Yes | — | Earliest allowed retry time. Mandatory in `retry_wait`. Check due time before claiming. |
| `lease_owner` | `text` | Yes | — | Identifier of the worker instance holding temporary ownership. Mandatory while running. |
| `lease_generation` | `bigint` | No | `0` | Nonnegative ownership generation. Increase on a new claim and use it to reject delayed writes from previous owners. |
| `lease_until` | `timestamptz` | Yes | — | Expiration time of the current claim. Required while running. Compare with database time. |
| `error_code` | `text` | Yes | — | Stable, safe machine-readable reason for the last relevant failure. |
| `error_message` | `text` | Yes | — | Sanitized context for operators. Exclude credentials, source text and raw provider responses. |
| `failed_at` | `timestamptz` | Yes | — | Timestamp of the most recent terminal failure. Retain across manual replay. |
| `last_event_id` | `uuid` | Yes | — | Logical outbox ID of the latest scheduled dispatch, preserved after failure. |
| `replay_count` | `integer` | No | `0` | Operator-authorized restarts, excluding automatic retries. |
| `started_at` | `timestamptz` | Yes | — | First successful claim time. Preserve it across retries when measuring total latency. |
| `completed_at` | `timestamptz` | Yes | — | Terminal completion time when recorded. Define reporting consistently for success, cancellation and final failure. |
| `created_at` | `timestamptz` | No | `now()` | Time the logical job was scheduled. |
| `updated_at` | `timestamptz` | No | `now()` | Last claim, progress update, retry or outcome recorded by the writer. |

## A job can be waiting while the source is processing

At `embedding`, a provider timeout can leave the job in `retry_wait` with `attempt = 2`. The target version stays `processing`. When the retry becomes due, another worker claims the same ID with a newer generation and resumes [accepted batches](ingestion_checkpoints.md).

A partial index helps find due retries and another helps find expired leases. Neither performs recovery. A service must poll them. Follow [worker reliability](../04-worker-reliability.md) and the [ten ingestion stages](../03-source-lifecycle.md).

See [failure and replay rules](../04-worker-reliability.md) before reopening failed work. A new dispatch receives a new event ID and a strictly increasing attempt.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `UNIQUE (source_version_id)`
- `FOREIGN KEY (workspace_id,source_version_id) REFERENCES source_versions(workspace_id,id)`

### Additional checks and generated values

- `CHECK (replay_count >= 0)`
- `CHECK (status <> 'failed' OR (failed_at IS NOT NULL AND error_code IS NOT NULL AND error_message IS NOT NULL AND last_event_id IS NOT NULL))`
- `CHECK (stage IN ('acquisition','extraction','normalization','cleaning','chunking','enrichment','embedding','indexing','validation','publication'))`
- `CHECK (status IN ('queued','running','retry_wait','completed','failed','cancelled'))`
- `CHECK (lease_generation >= 0)`
- `CHECK (attempt BETWEEN 1 AND max_attempts)`
- `CHECK (status <> 'retry_wait' OR next_attempt_at IS NOT NULL)`
- `CHECK (status <> 'running' OR (lease_owner IS NOT NULL AND lease_until IS NOT NULL))`

### Explicit indexes

- `CREATE INDEX ingestion_due ON ingestion_jobs(next_attempt_at) WHERE status='retry_wait'`
- `CREATE INDEX ingestion_expiry ON ingestion_jobs(lease_until) WHERE status='running'`
- `CREATE INDEX ingestion_scope ON ingestion_jobs(workspace_id,created_at DESC)`

---

Previous · [`source_versions`](source_versions.md)  |  [SQL baseline](../schema.sql)  |  Next · [`ingestion_checkpoints`](ingestion_checkpoints.md)
