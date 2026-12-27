# Index messages and HTTP routes

[Index](README.md) / Interface reference

Desk schedules ingestion when it accepts a URL or persisted paste or verifies an upload. Index consumes RabbitMQ deliveries. Learners use [Desk source routes](../samebench-desk/api/sources.md) to check progress.

## Ingestion request

Use `samebench.work`, routing key `source.ingestion.v1` and queue `ingest.work.v1` under the [proposed bindings](../contracts.md). Set AMQP `message_id` to the outbox UUID in `event_id`, `correlation_id` to `outbox_events.correlation_id` and content type to `application/json`.

```json
{
  "type": "source.ingestion.v1",
  "event_id": "80000000-0000-4000-8000-000000000011",
  "job_id": "80000000-0000-4000-8000-000000000006",
  "workspace_id": "80000000-0000-4000-8000-000000000002",
  "source_id": "80000000-0000-4000-8000-000000000003",
  "version": 1, "attempt": 1,
  "occurred_at": "2026-12-26T10:00:00Z", "trace_id": "tr_1"
}
```

Here `version` is the positive integer source revision. Validate the job’s `source_version_id` against the revision row for the workspace, source and version. Verify the target and attempt. Load the private storage reference from PostgreSQL. A message is never permission to fetch an arbitrary address.

## Results and replay

| Event or outcome | Fields and effect |
| --- | --- |
| `source.ready.v1` | New event ID, job, scope, revision, `chunk_count`, `coverage`, timestamp and trace. Desk can read the catalog independently |
| `source.ingestion.v1` retry | Same job and revision, new attempt and event ID with delayed availability |
| Terminal failure in PostgreSQL | Record the failed job, attempt, stage, safe reason, timestamp and dispatch reference. Preserve the last published revision. |

Use database stage names such as `embedding`. A transport redelivery retains the event ID. Persist an unassignable delivery in [worker_failures](../database/tables/worker_failures.md) before ACK. No V1 dead-letter queue is configured. Follow [publication and recovery](publication.md).

## Private HTTP

Expose authenticated `GET /health`, `GET /ready` and `GET /metrics`. See [scopes, headers, examples and failure codes](../worker-operations.md). Pause new claims on shared dependency failure. These routes cannot submit ingestion work.
