# `post_call_jobs`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Conversation records and post-call work

**One row represents** one independently retryable task per call and task type.

Archival, explanation synthesis and learning analysis have different failure modes. If analysis is delayed, the user can still open a completed report.

- **Writers**  Recall and its recovery process.
- **Readers**  Desk report status, Recall and recovery process.
- **References**  [`sessions`](sessions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Durable work ID for the task, independent of message delivery IDs. |
| `session_id` | `uuid` | No | — | Finalized call that supplies the input. Used with `task_type` to deduplicate creation. |
| `task_type` | `text` | No | — | One of the three supported operations listed below. |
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

## What each task produces

| Task | Output | Completion rule |
|---|---|---|
| `archive_transcript` | [transcripts](transcripts.md) and private S3 JSON | Verify bytes, checksum and turn count before recording the archive. |
| `conversation_synthesis` | [session_artifacts](session_artifacts.md) and call title | Validate the learner report against delivered dialogue. |
| `learning_analysis` | Evidence-backed changes to [workspace_memory](workspace_memory.md) and optional general notes | Reconcile concurrent memory changes and commit progress with job completion. |

The database enforces at most one row per pair. The consumer must create all three for a normal completed call. The table does not calculate an overall status. The UI can display report availability, archival status and analysis progress independently. A retry updates only the affected job. See [worker reliability](../04-worker-reliability.md).

See [failure and replay rules](../04-worker-reliability.md) before reopening failed work. A new dispatch receives a new event ID and a strictly increasing attempt.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (session_id) REFERENCES sessions(id)`
- `UNIQUE (session_id,task_type)`

### Additional checks and generated values

- `CHECK (replay_count >= 0)`
- `CHECK (status <> 'failed' OR (failed_at IS NOT NULL AND error_code IS NOT NULL AND error_message IS NOT NULL AND last_event_id IS NOT NULL))`
- `CHECK (task_type IN ('archive_transcript','conversation_synthesis','learning_analysis'))`
- `CHECK (status IN ('queued','running','retry_wait','completed','failed','cancelled'))`
- `CHECK (lease_generation >= 0)`
- `CHECK (attempt BETWEEN 1 AND max_attempts)`
- `CHECK (status <> 'retry_wait' OR next_attempt_at IS NOT NULL)`
- `CHECK (status <> 'running' OR (lease_owner IS NOT NULL AND lease_until IS NOT NULL))`

### Explicit indexes

- `CREATE INDEX post_call_due ON post_call_jobs(next_attempt_at) WHERE status='retry_wait'`
- `CREATE INDEX post_call_expiry ON post_call_jobs(lease_until) WHERE status='running'`

---

Previous · [`transcripts`](transcripts.md)  |  [SQL baseline](../schema.sql)  |  Next · [`session_artifacts`](session_artifacts.md)
