# Worker reliability and shared writes

[Overview](README.md) · [Previous · Ingestion](03-source-lifecycle.md) · [Next · Verification](05-verification.md)

A job describes work. An outbox row describes a message the system intends to publish. A checkpoint identifies output already accepted by the database. Different IDs protect different operations.

## Retry the right thing

| Situation | Keep stable | What changes |
|---|---|---|
| Relay lost the broker confirmation | Outbox ID, business key, job and attempt | Dispatch attempt count and relay lease |
| Worker receives the same message twice | All business identities | Recheck state and skip work already completed |
| Provider timed out and the retry budget permits another try | Job ID and immutable input | Increment job attempt, set due time and create a new outbox event |
| Worker stopped heartbeating | Durable job and valid checkpoints | Invalidate the old lease and arrange bounded recovery |
| User supplied a different PDF | Logical source ID | New revision, manifest, job and event |
| Learning analysis finished against an old memory revision | Evidence and call identity | Reload and reconcile the patch against current memory |

## Transactional outbox

1. The writer records the business change and a uniquely keyed [outbox event](tables/outbox_events.md) in one PostgreSQL transaction. A failure rolls back both.
2. A relay claims due, unpublished events. It records an owner, increments the dispatch lease generation and sets an expiry. Keep the claim transaction short.
3. The relay publishes outside the transaction. For mandatory work routes, handle unroutable returns as well as publisher confirmations. Set `published_at` only after the relevant routing and confirmation conditions hold and the relay still owns the event.
4. The consumer validates the message against authoritative rows. Commit the result or retry decision before acknowledging RabbitMQ.

A crash between confirmation and the database update can publish a duplicate. Consumers therefore need both a stable identity and a durable check of the outcome. `published_at` cannot prove the receiving job finished.

**Example.** The ingestion request key `ingest:J1:attempt:1` survives a relay retry. A provider retry uses `ingest:J1:attempt:2`. Call completion can use `session.completed:C1`. These are illustrative key formats. Reserve distinct namespaces for unrelated event types.

## Execution leases

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> completed
    running --> retry_wait
    retry_wait --> running
    running --> failed
    failed --> queued : Authorized replay
    running --> cancelled
    queued --> cancelled
    retry_wait --> cancelled
```

This diagram shows the intended worker transitions. SQL checks state values and required lease or retry fields. Workers enforce the order, timing and eligibility of transitions.

The following rules apply to [ingestion jobs](tables/ingestion_jobs.md) and [post-call jobs](tables/post_call_jobs.md). The outbox has a separate dispatch lease. A lease is temporary permission to write work results. Its generation distinguishes successive owners, even if an instance name gets reused.

| Status | Meaning and next action |
|---|---|
| `queued` | Eligible for a matching initial delivery after validation. |
| `running` | An owner and expiry are present. Renew while legitimately working. |
| `retry_wait` | A next-attempt time is mandatory. Ignore obsolete attempts and wait for the schedule. |
| `completed` | Result committed. A duplicate delivery should exit without making another provider call. |
| `failed` | Attempt budget exhausted or permanent error. Keep a safe reason and use a controlled recovery policy. |
| `cancelled` | Work withdrawn or superseded. Reject late results. |

### Claim example

After checking the job’s source, target and workspace, use a conditional update inside the short claim transaction. Bind job ID, workspace ID, version row ID, expected attempt, worker identity and event UUID as `$1` through `$6`. Sixty seconds is illustrative. Choose an expiry and renewal schedule that fit the worker.

```sql
UPDATE ingestion_jobs
SET status = 'running', lease_owner = $5,
    lease_generation = lease_generation + 1,
    lease_until = clock_timestamp() + interval '60 seconds',
    started_at = coalesce(started_at, now()),
    next_attempt_at = NULL, updated_at = now()
WHERE id = $1 AND workspace_id = $2 AND source_version_id = $3
  AND last_event_id = $6 AND attempt = $4 AND status IN ('queued','retry_wait')
  AND (next_attempt_at IS NULL OR next_attempt_at <= clock_timestamp())
RETURNING lease_generation, lease_until;
```

Zero rows means this worker did not acquire the job. Inspect state before deciding how to handle the delivery. The query alone does not validate the target or recover expired running rows.

### Prevent stale writes

Worker A holds generation 7 and stalls after sending an embedding request. Recovery expires its claim, and B starts with a higher generation. When A returns it must check the current generation, owner, running state, expiry and source eligibility inside the transaction that persists its output. If it lost the lease, roll back the entire batch. Guarding only the final job update would leave stale chunk writes behind.

Use generation-specific private artifact locations when multiple workers may upload. The winning transaction records the accepted reference. Clean orphaned objects later.

### Resume after failure

- **Transient error** · When `attempt < max_attempts`, schedule the next attempt, write its due outbox message and release the lease together. A default maximum of four includes the original attempt.
- **Expired running job** · A recovery process checks the current input and ownership under lock, invalidates stale ownership and arranges a bounded retry or terminal state. An index locates rows but does not run this process.
- **Uncertain commit** · Reread the job and its checkpoints before repeating work. External requests may need to run again if their results were never recorded.
- **Invalid input** · Record an actionable reason. A new upload gets a new version. Suppress retries that cannot repair the input.

## Concurrent memory updates

The three durable scopes are [user notes](tables/user_profiles.md), [workspace progress](tables/workspace_memory.md) and [live-call checkpoints](tables/session_memory.md). Build a patch from validated evidence and apply it to the state you actually read. This example binds the workspace ID, expected revision, reconciled progress Markdown, authenticated owner and handoff Markdown.

```sql
UPDATE workspace_memory AS m
SET learning_state_md = $3::text, notes_md = $5::text,
    revision = m.revision + 1, updated_at = now()
FROM workspaces AS w
WHERE m.workspace_id = $1 AND m.revision = $2
  AND w.id = m.workspace_id AND w.user_id = $4 AND w.deleted_at IS NULL
RETURNING m.revision;
```

If no row matches, check access and distinguish unsaved initial state from a newer revision. Initialize a missing row under an ownership check or reload the latest evidence and reapply only the relevant change. Avoid retrying an old full document blindly.

For learning analysis, commit the accepted patch and the job’s terminal transition together under the current job lease. A redelivery can then observe completion without applying the same evidence twice.

## Failure handling without a dead-letter queue

Carry `outbox_events.correlation_id` as the AMQP correlation ID on every handoff. The message ID identifies one outbox row. Jobs retain `last_event_id` from the initial or latest scheduled dispatch. Write that ID with the job and matching outbox record. On claim, compare the validated event ID to this value as well as checking scope, status, due time and attempt.

| Situation | Durable action before ACK |
|---|---|
| Invalid envelope or no trustworthy job identity | Upsert a sanitized [worker failure](tables/worker_failures.md) using its delivery fingerprint. Exclude the message body. |
| Valid job exhausted its budget or cannot proceed | Under the current lease set `failed`, `failed_at`, `completed_at`, `error_code` and `error_message`. Keep attempt and event references. Clear the lease and retry deadline. For Index, fail only the current target and preserve any earlier active version. |
| Stale delivery | Verify the committed newer dispatch, cancellation or result. Never reset the current job. |
| Database write failed or outcome uncertain | Withhold ACK and reconcile the persisted outcome before repeating work. |

**Manual replay.** Resolve the cause first. Lock and recheck the failed job, current authorization, revision or sealed session, checkpoints and previously committed effects. Skip completed work. An authorized replay permits the next attempt. If exhausted, extend the budget by one. Atomically set `max_attempts = greatest(max_attempts, attempt + 1)`, increment `attempt` and `replay_count`, clear `completed_at`, move to `queued` and schedule a new outbox ID. Keep the prior failure time and safe reason for diagnosis. Restore a still-current failed source version to `queued` in the same transaction. Preserve correlation and use the new attempt in the dispatch key. An older event cannot claim this attempt. Corrected source content requires a new revision.
