# Data consistency and delivery

## Identify what must commit together

Name the owner of each write and the invariant that must survive a concurrent request or crash. Use a transaction for one business operation. Protect races with a unique constraint, conditional update, revision check or row lock as appropriate. Check affected rows. Keep slow network calls outside locks.

Use a single migration history for a shared schema. For an approved change, identify readers and writers, stage compatible schema changes before dependent code, backfill safely, verify counts and plan recovery. Check a clean database and an upgrade from the previous state. Defer destructive cleanup until old consumers are gone.

For retryable commands scope the idempotency key to the principal and operation, persist a request fingerprint and result reference, and reject reuse with a different payload. Recheck access before replaying the outcome.

## Publish committed work

When a write obligates publication, store the change and outbox event in the same transaction. Have a relay publish committed events and confirm routing and broker acceptance before marking them published. A crash after publication can produce a duplicate.

Use a typed, versioned contract. Include event ID, type, version, producer, occurrence time, correlation context and validated data. Prefer stable references and revisions for work requests. Include immutable facts when replay must reproduce a historical decision. Check producer and consumer against the same fixture, including older supported versions.

## Consume safely

1. Decode and validate the envelope. Resolve authoritative ownership and revision. Route malformed input through the configured terminal policy, including a safe diagnostic when no job ID exists.
2. Claim work atomically. Keep a lease or equivalent recovery mechanism for abandoned claims. Fence completion by claim and revision so a stale worker cannot overwrite newer results.
3. Run bounded work. Use durable operation keys for external side effects. A database transaction alone cannot prevent repeating an external call after a crash.
4. Commit results, status and any required follow-up events together. Acknowledge only after the outcome or retry handoff is durable. On redelivery, acknowledge completed work without repeating its effects.

| Failure | Action |
|---|---|
| Timeout after a side effect may have succeeded | Reconcile by operation key before repeating |
| Temporary outage or throttling | Respect retry hints, apply exponential backoff with jitter and cap attempts and elapsed time |
| Unsupported input or invalid credentials | Record a safe reason and surface the required correction |
| Retry budget exhausted | Persist attempts, timestamps, reason and replay reference using the agreed recovery mechanism |
| Outcome cannot be committed | Leave a recoverable delivery or lease and back off |

Choose one retry owner per operation. Account for retries inside SDKs. On manual replay verify the current revision, permissions and prior effects.

## Shut down deliberately

Keep liveness local to the process. Bound readiness probes for required dependencies. On termination mark unready, stop intake, drain active work within a deadline, cancel and join remaining tasks, preserve recoverable work and close clients last. Verify shutdown during a write and after commit but before acknowledgement.
