# `outbox_events`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Metering and delivery

**One row represents** one logical message awaiting or recording publication.

This table closes the gap between committing database changes and notifying RabbitMQ. The transaction records the event. A relay later delivers it, so a broker outage does not lose the request.

- **Writers**  Desk, Tutor and workers enqueue events. The relay updates dispatch fields.
- **Readers**  Outbox relay and operational recovery.


## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Message identity. Reuse across transport-level publication retries. |
| `event_type` | `text` | No | — | Business event name and version, such as `source.ingestion.v1`. |
| `aggregate_id` | `uuid` | No | — | UUID of the event subject, such as a job or a session. Interpret it according to event type. This is a logical reference. |
| `correlation_id` | `uuid` | No | — | Stable internal request UUID propagated across handoffs and retries. Generate one at the origin of autonomous work. |
| `deduplication_key` | `text` | No | — | Unique key for a business occurrence. Include attempt when each scheduled retry needs a new event. |
| `exchange_name` | `text` | No | — | RabbitMQ exchange selected by the publisher contract. |
| `routing_key` | `text` | No | — | Binding selector for the intended queue or subscribers. |
| `payload` | `jsonb` | No | — | JSON object of versioned IDs and safe routing context. Exclude transcripts, credentials, file contents and signed URLs. |
| `available_at` | `timestamptz` | No | `now()` | Earliest time the relay should try to publish. Use a future time for backoff. |
| `dispatch_attempts` | `integer` | No | `0` | Count of relay publication attempts. This is separate from worker execution attempts. |
| `lease_owner` | `text` | Yes | — | Relay instance that claimed this event. |
| `lease_generation` | `bigint` | No | `0` | Relay ownership generation. Increment on claim and check it before marking publication. |
| `lease_until` | `timestamptz` | Yes | — | Expiry for reclaiming an abandoned dispatch. |
| `published_at` | `timestamptz` | Yes | — | Time of confirmed publication under the routing policy. Null means still pending. It says nothing about worker completion. |
| `created_at` | `timestamptz` | No | `now()` | When the generating transaction recorded this event. |

## One request, two kinds of retry

For job J1, an example business key is `ingest:J1:attempt:1`. A lost broker confirmation can cause the relay to send the same event ID twice. The consumer checks the durable job before acting. A scheduled processing retry creates a different event with key `ingest:J1:attempt:2` and the same job ID.

The partial index finds unpublished rows by due time. The relay must still exclude leases held by another live dispatcher. There is no physical foreign key to a single domain table because events have different subjects. See [worker reliability](../04-worker-reliability.md).

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `UNIQUE (deduplication_key)`

### Additional checks and generated values

- `CHECK (lease_generation >= 0)`
- `CHECK (jsonb_typeof(payload)='object')`
- `CHECK (dispatch_attempts >= 0)`

### Explicit indexes

- `CREATE INDEX outbox_correlation ON outbox_events(correlation_id)`
- `CREATE INDEX outbox_due ON outbox_events(available_at,id) WHERE published_at IS NULL`

---

Previous · [`usage_events`](usage_events.md)  |  [SQL baseline](../schema.sql)  |  Next · [Source catalog](../views/source_catalog.md)
