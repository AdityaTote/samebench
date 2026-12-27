# `worker_failures`

[Database overview](../README.md) · [Table map](../01-table-map.md) · [Master SQL](../schema.sql)

**One row represents** one rejected delivery that cannot safely be attributed to a valid job.

Index and Recall record invalid envelopes here. A valid job that exhausts retries stays in [ingestion_jobs](ingestion_jobs.md) or [post_call_jobs](post_call_jobs.md).

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Internal incident ID. |
| `worker` | `text` | No | — | Consumer responsible for this disposition. |
| `queue_name` | `text` | No | — | Known input queue from the consumer configuration. |
| `failure_key` | `text` | No | — | Stable fingerprint for this delivery, scoped to the worker and queue. |
| `event_id` | `uuid` | Yes | — | Validated outbox reference when resolvable. |
| `correlation_id` | `uuid` | Yes | — | Trusted originating request reference when available. |
| `error_code` | `text` | No | — | Stable reason such as INVALID_ENVELOPE. |
| `error_message` | `text` | No | — | Short sanitized description. |
| `attempts` | `integer` | No | `1` | Observed deliveries for this fingerprint. |
| `first_failed_at` | `timestamptz` | No | `now()` | First observation. |
| `last_failed_at` | `timestamptz` | No | `now()` | Most recent observation. |
| `resolved_at` | `timestamptz` | Yes | — | Time an operator reconciled the incident. |

## How to use this table

Use a digest of delivery bytes and trusted message identity where available. Never retain the original body, credentials or private content. A redelivery updates the attempt count and last observation under the unique key. Commit before acknowledging.

Use the verified event ID to locate the original [outbox record](outbox_events.md). These diagnostic IDs are logical references so that an unknown sender cannot prevent persistence through a foreign key. Recover from authorized database state only. If no trusted reference exists, investigate and resolve the incident without replaying the rejected bytes. See [recovery](../04-worker-reliability.md).

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `UNIQUE (worker,queue_name,failure_key)`

### Additional checks and generated values

- `CHECK (worker IN ('index','recall'))`
- `CHECK (attempts > 0)`
- `CHECK (last_failed_at >= first_failed_at)`

### Explicit indexes

- `CREATE INDEX worker_failures_open ON worker_failures(last_failed_at) WHERE resolved_at IS NULL`
