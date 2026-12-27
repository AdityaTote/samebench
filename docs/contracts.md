# Integration contracts

[Engineering guide](README.md) / Service boundaries

| Trigger | Sender → receiver | Contract and completion signal |
| --- | --- | --- |
| Register or sign in | Client → Desk | [Authentication](samebench-desk/api/authentication.md) issues application access and a rotating login |
| Add a resource | Client → Desk, optionally S3 | [Source API](samebench-desk/api/sources.md) returns 202 after job and outbox commit |
| Process the source | Desk → Index | [Ingestion request](samebench-index/api.md) identifies a revision, job and attempt |
| Check readiness | Client → Desk, Tutor → database | [Catalog](database/views/source_catalog.md) separates progress and availability |
| Join or reconnect | Client → Desk → client → Tutor | [Sessions](samebench-desk/api/sessions.md) issues a grant. [Signaling](samebench-tutor/api.md) consumes it |
| Ask about notes | Tutor → PostgreSQL | [Visible chunks](database/views/visible_chunks.md) supplies authorized evidence |
| End a lesson | Tutor → Recall | [Completion and task messages](samebench-recall/api.md) create independent jobs |
| Read a report | Client → Desk | [Results API](samebench-desk/api/results.md) serves outcomes independently |
| Observe a worker | Internal probe → Index or Recall | [Authenticated operations](worker-operations.md) |

## Proposed RabbitMQ bindings

| Producer | Exchange | Routing key | Queue or effect |
| --- | --- | --- | --- |
| Desk or Index retry | `samebench.work` | `source.ingestion.v1` | `ingest.work.v1` |
| Index | `samebench.events` | `source.ready.v1` | Optional subscribers. Desk reads the catalog regardless |
| Tutor | `samebench.events` | `session.completed.v1` | `recall.sessions.v1` |
| Recall | `samebench.work` | `recall.task.v1` | `recall.work.v1` |

Use durable queues and exchanges, persistent messages and the outbox UUID as AMQP message ID. Set AMQP `correlation_id` to the durable request UUID in `outbox_events.correlation_id`. Propagate it through retries and related work independently of the job and event IDs. The two contracts have distinct wire formats. Index uses a flat event where `version` is the source revision. Recall uses a nested payload where `payload.version` is the format version. Never interpret one as the other. Keep credentials, signed URLs, original content and memory out of messages.

## Commit, publish and acknowledge

1. **Commit.** Write the business change and an outbox record together. A business key deduplicates repeated scheduling of the same outcome.
2. **Publish.** A relay claims due rows. Check routing and broker confirmation before setting `published_at`. For mandatory routes, including `session.completed.v1`, an unroutable message remains outstanding. Optional ready notifications can have no subscribers.
3. **Validate.** Resolve the current owner, aggregate, revision, job and expected attempt from PostgreSQL. Commit [safe incident details](database/tables/worker_failures.md) for an unassignable delivery before ACK. Acknowledge a stale duplicate after verifying durable state.
4. **Claim.** Assign an owner and expiry and increment the lease generation. Renew it while working. Release database connections during downloads, OCR and model requests.
5. **Finish.** Recheck eligibility, owner, attempt, running state, generation and expiry inside the result transaction. Commit the output with job completion before ACK. A replaced worker cannot publish.
6. **Retry.** Keep the job ID. Advance the attempt, schedule a due outbox record and set `retry_wait` and `next_attempt_at` atomically. Use bounded backoff with jitter. Default budget is four attempts including the first.
7. **Recover.** Reconcile expired leases and uncertain commits. Recheck durable state before replay. Record terminal failure or cancellation on the job before acknowledging. V1 uses PostgreSQL for recovery and has no dead-letter queue.

A broker can deliver the same message more than once. Deduplicate durable outcomes. A new billable provider request may still incur a second charge. See [metering](database/tables/usage_events.md) and [worker reliability](database/04-worker-reliability.md).
